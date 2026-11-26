import torch
import numpy as np
import cv2
import base64
from PIL import Image
from typing import Optional


class GradCAM:
    """
    Explainable AI CAM implementation supporting standard Grad-CAM and LayerCAM (spatial element-wise weighting).
    Features robust hook lifecycle management, context manager support, and memory safety.
    """
    def __init__(self, model: torch.nn.Module, target_layer: torch.nn.Module):
        self.model = model
        self.target_layer = target_layer
        self.activations: Optional[torch.Tensor] = None
        self.gradients: Optional[torch.Tensor] = None
        self._hooks_registered = False
        self._register_hooks()

    def _register_hooks(self):
        self.forward_hook = self.target_layer.register_forward_hook(self._save_activation)
        self.backward_hook = self.target_layer.register_full_backward_hook(self._save_gradient)
        self._hooks_registered = True

    def _save_activation(self, module, input, output):
        # Detach and keep on current device
        self.activations = output.detach()

    def _save_gradient(self, module, grad_input, grad_output):
        if grad_output and grad_output[0] is not None:
            self.gradients = grad_output[0].detach()

    def clear_state(self):
        """Reset captured activations and gradients to prevent stale state across inference runs."""
        self.activations = None
        self.gradients = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.remove_hooks()

    def remove_hooks(self):
        """Safely unregister PyTorch forward and backward hooks to prevent memory leaks."""
        if self._hooks_registered:
            try:
                self.forward_hook.remove()
            except Exception:
                pass
            try:
                self.backward_hook.remove()
            except Exception:
                pass
            self._hooks_registered = False

    def generate(
        self,
        input_tensor: torch.Tensor,
        class_idx: Optional[int] = None,
        method: str = "gradcam",
        noise_threshold: float = 0.15
    ) -> np.ndarray:
        """
        Computes the class activation map via backward pass on the target class score.
        
        Args:
            input_tensor: (1, C, H, W) normalized torch Tensor.
            class_idx: Target class index. If None, uses argmax prediction.
            method: 'gradcam' (standard global average pooling) or 'layercam' (element-wise spatial weighting).
            noise_threshold: Values below this normalized intensity are suppressed to eliminate diffuse background haze.
        """
        self.clear_state()
        self.model.eval()

        with torch.enable_grad():
            tensor_in = input_tensor.clone().detach().requires_grad_(True)
            self.model.zero_grad()

            output = self.model(tensor_in)
            if class_idx is None:
                class_idx = output.argmax(dim=1).item()

            score = output[0, class_idx]
            score.backward(retain_graph=False)

            if self.gradients is None or self.activations is None:
                # Return empty map if hooks failed to capture tensors
                h, w = input_tensor.shape[2], input_tensor.shape[3]
                return np.zeros((h, w), dtype=np.float32)

            gradients = self.gradients[0]      # shape: [C, H_feat, W_feat]
            activations = self.activations[0]  # shape: [C, H_feat, W_feat]

            if method.lower() == "layercam":
                # LayerCAM: spatial element-wise weighting.
                # Avoids global average pooling wash, preserving precise focal consolidations.
                # w_ij^c = relu(g_ij^c)
                positive_grads = torch.clamp(gradients, min=0)
                cam = torch.sum(positive_grads * activations, dim=0)
            elif method.lower() == "gradcam++":
                # Grad-CAM++ with second-derivative weighting
                grad_2 = gradients.pow(2)
                grad_3 = gradients.pow(3)
                sum_act = torch.sum(activations, dim=(1, 2), keepdim=True)
                alpha_denom = 2 * grad_2 + sum_act * grad_3
                alpha_denom = torch.where(alpha_denom != 0, alpha_denom, torch.ones_like(alpha_denom))
                alphas = grad_2 / alpha_denom
                weights = torch.sum(alphas * torch.clamp(gradients, min=0), dim=(1, 2), keepdim=True)
                cam = torch.sum(weights * activations, dim=0)
            else:
                # Standard Grad-CAM: Global Average Pooling of gradients across spatial dimensions
                weights = torch.mean(gradients, dim=(1, 2), keepdim=True)
                cam = torch.sum(weights * activations, dim=0)

            # Keep positive influence features
            cam = torch.clamp(cam, min=0)

            # Robust normalization
            cam_min = cam.min()
            cam_max = cam.max()
            if (cam_max - cam_min) > 1e-6:
                cam = (cam - cam_min) / (cam_max - cam_min)
            else:
                return np.zeros((input_tensor.shape[2], input_tensor.shape[3]), dtype=np.float32)

            # Suppress low-level background noise floor but keep map if everything below threshold
            if noise_threshold > 0.0:
                mask = cam >= noise_threshold
                if mask.any():
                    cam = cam * mask.float()
                    # Re‑scale the active region back to [0,1]
                    active_min = cam[mask].min()
                    active_max = cam[mask].max()
                    if (active_max - active_min) > 1e-6:
                        cam[mask] = (cam[mask] - active_min) / (active_max - active_min)
                else:
                    # No values survive threshold – fall back to original normalized cam
                    cam = (cam - cam_min) / (cam_max - cam_min + 1e-8)

            return cam.cpu().numpy().astype(np.float32)


def overlay_heatmap_on_image(
    original_image: Image.Image,
    heatmap_np: Optional[np.ndarray],
    alpha: float = 0.45,
    threshold: float = 0.10
) -> str:
    """
    Overlays a 2D activation heatmap on the original scan using transparent alpha blending.
    
    CRITICAL FIX FOR PURPLE ARTIFACTS:
    - If heatmap is empty, all-zero, or below detection threshold, returns the CLEAN original scan.
    - Zero/low-activation pixels have alpha=0.0 (100% transparent), so healthy bone/lung tissue
      is completely clean and natural with ZERO purple or blue tint.
    """
    img = np.array(original_image.convert("RGB"))
    img_bgr = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
    h, w, _ = img_bgr.shape

    # Check for empty, near-zero, or constant heatmap: return None so no purple/blank overlay is generated
    if (
        heatmap_np is None
        or heatmap_np.size == 0
        or float(np.max(heatmap_np)) <= 1e-5
        or float(np.max(heatmap_np) - np.min(heatmap_np)) <= 1e-5
    ):
        return None

    # Resize heatmap to match image dimensions
    heatmap_resized = cv2.resize(heatmap_np, (w, h), interpolation=cv2.INTER_LINEAR)

    # Normalize safely
    h_min, h_max = float(np.min(heatmap_resized)), float(np.max(heatmap_resized))
    if (h_max - h_min) > 1e-6:
        heatmap_norm = (heatmap_resized - h_min) / (h_max - h_min)
    else:
        _, buffer = cv2.imencode(".jpg", img_bgr)
        base64_str = base64.b64encode(buffer).decode("utf-8")
        return f"data:image/jpeg;base64,{base64_str}"

    # Per-pixel alpha blending: pixels with activation <= threshold are 100% transparent (alpha = 0)
    # This prevents the dark-blue/purple JET(0) artifact from covering normal tissue.
    alpha_mask = np.clip((heatmap_norm - threshold) / (1.0 - threshold), 0.0, 1.0) * alpha
    alpha_mask = alpha_mask[:, :, np.newaxis]  # shape: [H, W, 1]

    # Generate JET colormap
    heatmap_colored = cv2.applyColorMap(np.uint8(255.0 * heatmap_norm), cv2.COLORMAP_JET)

    # Blend selectively
    blended = (1.0 - alpha_mask) * img_bgr.astype(np.float32) + alpha_mask * heatmap_colored.astype(np.float32)
    blended = np.clip(blended, 0, 255).astype(np.uint8)

    _, buffer = cv2.imencode(".jpg", blended)
    base64_str = base64.b64encode(buffer).decode("utf-8")
    return f"data:image/jpeg;base64,{base64_str}"
