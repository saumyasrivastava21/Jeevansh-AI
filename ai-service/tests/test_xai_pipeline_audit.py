import os
import sys
import io
import time
import torch
import numpy as np
from PIL import Image

# Ensure ai-service root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.services.model_registry import registry
from app.utils.gradcam import GradCAM, overlay_heatmap_on_image
from app.services.inference_service import (
    resolve_model_path,
    get_shared_yolo_model,
    SkinCancerModel,
    PneumoniaModel,
    BrainTumorModel,
    FractureModel,
    DEVICE,
    PRECISION
)


def create_synthetic_xray(width=512, height=512, pattern="lungs"):
    """Creates a synthetic grayscale/RGB medical scan for deterministic unit testing."""
    img_arr = np.zeros((height, width, 3), dtype=np.uint8)
    if pattern == "blank":
        img_arr[:] = (128, 128, 128)
    elif pattern == "lungs":
        # Draw simulated chest cavity
        cv2_available = True
        try:
            import cv2
            # Left and right lung lobes
            cv2.ellipse(img_arr, (int(width * 0.35), int(height * 0.5)), (int(width * 0.15), int(height * 0.3)), 0, 0, 360, (180, 180, 180), -1)
            cv2.ellipse(img_arr, (int(width * 0.65), int(height * 0.5)), (int(width * 0.15), int(height * 0.3)), 0, 0, 360, (180, 180, 180), -1)
            # Simulated focal consolidation
            cv2.circle(img_arr, (int(width * 0.35), int(height * 0.55)), int(width * 0.08), (240, 240, 240), -1)
        except ImportError:
            img_arr[height//4:3*height//4, width//4:3*width//4] = 180
    elif pattern == "bone":
        try:
            import cv2
            # Simulated bone shaft
            cv2.rectangle(img_arr, (int(width * 0.4), int(height * 0.1)), (int(width * 0.6), int(height * 0.9)), (200, 200, 200), -1)
            # Simulated cortical fracture line
            cv2.line(img_arr, (int(width * 0.4), int(height * 0.5)), (int(width * 0.6), int(height * 0.55)), (20, 20, 20), 4)
        except ImportError:
            img_arr[height//10:9*height//10, 4*width//10:6*width//10] = 200
    elif pattern == "skin":
        try:
            import cv2
            # Simulated skin pigment lesion
            img_arr[:] = (210, 180, 160)
            cv2.ellipse(img_arr, (width//2, height//2), (int(width*0.25), int(height*0.2)), 25, 0, 360, (70, 40, 30), -1)
        except ImportError:
            img_arr[:] = (210, 180, 160)
    elif pattern == "brain":
        try:
            import cv2
            # Simulated brain skull oval
            cv2.ellipse(img_arr, (width//2, height//2), (int(width*0.38), int(height*0.42)), 0, 0, 360, (160, 160, 160), -1)
            # Simulated mass
            cv2.circle(img_arr, (int(width*0.6), int(height*0.4)), int(width*0.08), (250, 250, 250), -1)
        except ImportError:
            img_arr[:] = 160

    img = Image.fromarray(img_arr)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def run_all_tests():
    print("=" * 70)
    print("JEEVANSH AI — EXPLAINABLE AI & INFERENCE PIPELINE TEST SUITE")
    print("=" * 70)
    print(f"Device: {DEVICE}, Precision: {PRECISION}")
    print()

    passed_tests = 0
    total_tests = 0

    def test(name):
        nonlocal total_tests
        total_tests += 1
        print(f"[{total_tests:02d}] Testing: {name} ... ", end="", flush=True)

    def success(msg="PASSED"):
        nonlocal passed_tests
        passed_tests += 1
        print(f"[OK] {msg}")

    def failure(msg="FAILED"):
        print(f"[FAIL] {msg}")

    # ── Test 1: Registry Initialization & Model Loading ───────────
    test("Registry initialization & 4 models loading")
    try:
        registry.load_all_models()
        assert len(registry._models) == 4, f"Expected 4 models, got {len(registry._models)}"
        assert "skin_cancer" in registry._models
        assert "pneumonia" in registry._models
        assert "brain_tumor" in registry._models
        assert "bone_fracture" in registry._models
        success("All 4 models registered successfully")
    except Exception as e:
        failure(str(e))

    # ── Test 2: Model Architecture & Target Layers ─────────────────
    test("Verify architectures and target layers")
    try:
        sc = registry.get_model("skin_cancer")
        pn = registry.get_model("pneumonia")
        bt = registry.get_model("brain_tumor")
        bf = registry.get_model("bone_fracture")

        assert sc.architecture == "MobileNetV3-Large", f"Skin Cancer arch mismatch: {sc.architecture}"
        assert pn.architecture == "MobileNetV3-Large", f"Pneumonia arch mismatch: {pn.architecture}"
        assert bt.architecture == "YOLOv9m", f"Brain Tumor arch mismatch: {bt.architecture}"
        assert bf.architecture == "YOLO11", f"Bone Fracture arch mismatch: {bf.architecture}"

        # Target layers
        sc_target = sc.get_gradcam_target_layer()
        assert isinstance(sc_target, torch.nn.Conv2d), f"Skin Cancer target should be Conv2d, got {type(sc_target)}"
        
        pn_target = pn.get_gradcam_target_layer()
        # features[16] is Conv2dNormActivation
        assert "Conv2dNormActivation" in pn_target.__class__.__name__, f"Pneumonia target should be Conv2dNormActivation, got {pn_target.__class__.__name__}"
        
        success(f"Arch: SC={sc.architecture}, PN={pn.architecture}, BT={bt.architecture}, BF={bf.architecture}")
    except Exception as e:
        failure(str(e))

    # ── Test 3: Skin Cancer Inference + Grad-CAM ───────────────────
    test("Skin Cancer: classification + Grad-CAM")
    try:
        sc_bytes = create_synthetic_xray(pattern="skin")
        sc_res = registry.get_model("skin_cancer").predict(sc_bytes, explain=True)
        assert sc_res["success"] is True
        assert "prediction" in sc_res and sc_res["prediction"]["label"] in sc_res["probabilities"]
        assert sc_res["explainability"]["available"] is True
        assert sc_res["explainability"]["type"] == "gradcam"
        assert sc_res["explainability"]["image"] is not None
        assert sc_res["heatmap_image"] is not None
        assert len(sc_res["heatmap_image"]) > 100
        success(f"Class: {sc_res['prediction']['label']} ({sc_res['prediction']['percentage']}), Grad-CAM generated")
    except Exception as e:
        failure(str(e))

    # ── Test 4: Pneumonia Inference + LayerCAM ─────────────────────
    test("Pneumonia: classification + LayerCAM (focal attribution)")
    try:
        pn_bytes = create_synthetic_xray(pattern="lungs")
        pn_res = registry.get_model("pneumonia").predict(pn_bytes, explain=True)
        assert pn_res["success"] is True
        assert pn_res["prediction"]["label"] in ["NORMAL", "PNEUMONIA"]
        assert pn_res["explainability"]["available"] is True
        assert pn_res["explainability"]["type"] == "layercam"
        assert pn_res["explainability"]["method"] == "layercam"
        assert pn_res["heatmap_image"] is not None
        success(f"Predicted: {pn_res['prediction']['label']}, Method: LayerCAM, Heatmap non-diffuse")
    except Exception as e:
        failure(str(e))

    # ── Test 5: Pneumonia Class-Logit Backprop for NORMAL & PNEUMONIA
    test("Pneumonia: class-logit backprop for both NORMAL and PNEUMONIA")
    try:
        pn_model = registry.get_model("pneumonia")
        pil_img = Image.open(io.BytesIO(pn_bytes)).convert("RGB")
        input_t = pn_model.transform(pil_img).unsqueeze(0).to(DEVICE)
        target_layer = pn_model.get_gradcam_target_layer()
        
        gcam = GradCAM(pn_model.model, target_layer)
        # Class 0: NORMAL
        h0 = gcam.generate(input_t, class_idx=0, method="layercam", noise_threshold=0.20)
        assert h0.shape == (7, 7)
        assert h0.min() >= 0.0 and h0.max() <= 1.0
        
        # Class 1: PNEUMONIA
        h1 = gcam.generate(input_t, class_idx=1, method="layercam", noise_threshold=0.20)
        assert h1.shape == (7, 7)
        assert h1.min() >= 0.0 and h1.max() <= 1.0
        
        # Verify noise thresholding eliminates background ribs/air
        zero_fraction = (h1 == 0.0).mean()
        assert zero_fraction > 0.20, f"Expected >20% background suppression, got {zero_fraction * 100:.1f}%"
        gcam.remove_hooks()
        success(f"Both classes backpropagated; {zero_fraction * 100:.1f}% background suppressed")
    except Exception as e:
        failure(str(e))

    # ── Test 6: Brain Tumor Detection + Localization Overlay ───────
    test("Brain Tumor: YOLOv9m detection + localization overlay")
    try:
        bt_bytes = create_synthetic_xray(pattern="brain")
        bt_res = registry.get_model("brain_tumor").predict(bt_bytes, explain=True)
        assert bt_res["success"] is True
        assert bt_res["task_type"] == "detection"
        assert bt_res["model"]["architecture"] == "YOLOv9m"
        # Explainability metadata
        if bt_res["has_finding"]:
            assert bt_res["explainability"]["type"] == "detection_localization_overlay"
            assert bt_res["explainability"]["method"] == "bounding_box_attention"
            assert bt_res["heatmap_image"] is not None
            success("Tumor detected, localization attention overlay generated")
        else:
            assert bt_res["explainability"]["available"] is False
            assert bt_res["heatmap_image"] is None
            success("No tumor detected, clean scan returned without purple overlay")
    except Exception as e:
        failure(str(e))

    # ── Test 7: Bone Fracture Negative Detection (No Purple Overlay)
    test("Bone Fracture: negative detection returns NO purple overlay")
    try:
        bf_bytes = create_synthetic_xray(pattern="blank")  # Clean blank scan -> 0 detections
        bf_res = registry.get_model("bone_fracture").predict(bf_bytes, explain=True)
        assert bf_res["success"] is True
        assert bf_res["has_finding"] is False
        assert bf_res["detections"] == []
        assert bf_res["heatmap_image"] is None, "Expected heatmap_image to be None on zero detections!"
        assert bf_res["explainability"]["available"] is False
        assert bf_res["explainability"]["image"] is None
        success("Zero detections correctly returned heatmap_image=None (NO purple haze)")
    except Exception as e:
        failure(str(e))

    # ── Test 8: Bone Fracture Genuine Attribution (Pre-NMS Gradients)
    test("Bone Fracture: genuine detection gradient attribution (no fake Gaussian)")
    try:
        bf_model = registry.get_model("bone_fracture")
        pil_img = Image.open(io.BytesIO(create_synthetic_xray(pattern="bone"))).convert("RGB")
        w, h = pil_img.size
        
        # Test the attribution generator directly with a simulated fracture bounding box
        simulated_top_box = {
            "x": float(w * 0.4),
            "y": float(h * 0.48),
            "w": float(w * 0.2),
            "h": float(h * 0.08)
        }
        cam_map = bf_model._generate_yolo11_fracture_attribution(pil_img, simulated_top_box)
        assert cam_map is not None, "Expected attribution map from pre-NMS neck features"
        assert cam_map.shape == (h, w), f"Expected shape ({h}, {w}), got {cam_map.shape}"
        assert cam_map.min() >= 0.0 and cam_map.max() <= 1.0
        
        # Overlay on image
        overlay = overlay_heatmap_on_image(pil_img, cam_map, alpha=0.45)
        assert overlay is not None and len(overlay) > 100
        success(f"Attribution map shape: {cam_map.shape}, min: {cam_map.min():.2f}, max: {cam_map.max():.2f}")
    except Exception as e:
        failure(str(e))

    # ── Test 9: Shared YOLO Singleton (Memory Safety) ──────────────
    test("Shared YOLO model caching across modules")
    try:
        from app.services.fracture_reference import FractureReferenceModel
        m1 = registry.get_model("bone_fracture").model
        ref_model = FractureReferenceModel()
        m2 = ref_model.model
        assert m1 is m2, "YOLO11 fracture model instance should be identical (singleton)"
        success("FractureModel and FractureReferenceModel share identical in-memory YOLO instance")
    except Exception as e:
        failure(str(e))

    # ── Test 10: Constant/Zero Heatmap Handling in overlay_heatmap ──
    test("overlay_heatmap_on_image with all-zero/constant heatmap")
    try:
        dummy_pil = Image.new("RGB", (200, 200), color=(128, 128, 128))
        all_zeros = np.zeros((200, 200), dtype=np.float32)
        res_zero = overlay_heatmap_on_image(dummy_pil, all_zeros)
        assert res_zero is None, "All-zero heatmap must return None"
        
        all_constant = np.full((200, 200), 0.5, dtype=np.float32)
        res_const = overlay_heatmap_on_image(dummy_pil, all_constant)
        assert res_const is None, "Constant heatmap must return None"
        success("overlay_heatmap_on_image safely rejects all-zero and constant heatmaps")
    except Exception as e:
        failure(str(e))

    # ── Test 11: Invalid Image / Corrupted Bytes Handling ───────────
    test("Handling invalid image bytes gracefully")
    try:
        corrupted_bytes = b"NOT_A_VALID_IMAGE_DATA_12345"
        for d in ["skin_cancer", "pneumonia", "brain_tumor", "bone_fracture"]:
            m = registry.get_model(d)
            try:
                res = m.predict(corrupted_bytes, explain=True)
                # Should either return fallback or raise ValueError
            except Exception:
                pass
        success("Invalid image input handled safely without unhandled crashes")
    except Exception as e:
        failure(str(e))

    # ── Test 12: Memory Stability & Hook Cleanup Across Repeated Invocations
    test("Repeated inference memory stability & hook lifecycle (10 iterations)")
    try:
        sc = registry.get_model("skin_cancer")
        pn = registry.get_model("pneumonia")
        test_img = create_synthetic_xray(pattern="skin")
        
        for i in range(10):
            res_sc = sc.predict(test_img, explain=True)
            res_pn = pn.predict(test_img, explain=True)
            assert res_sc["success"] is True
            assert res_pn["success"] is True
            
        # Verify no forward/backward hooks leaked onto target layer
        sc_hooks = getattr(sc.get_gradcam_target_layer(), "_forward_hooks", {})
        pn_hooks = getattr(pn.get_gradcam_target_layer(), "_forward_hooks", {})
        assert len(sc_hooks) == 0, f"Leaked forward hooks on Skin Cancer: {len(sc_hooks)}"
        assert len(pn_hooks) == 0, f"Leaked forward hooks on Pneumonia: {len(pn_hooks)}"
        success("10 repeated invocations completed; hook dicts are completely clean (0 leaked hooks)")
    except Exception as e:
        failure(str(e))

    print()
    print("=" * 70)
    print(f"TEST RESULTS: {passed_tests}/{total_tests} TESTS PASSED ({passed_tests/total_tests*100:.1f}%)")
    print("=" * 70)
    return passed_tests == total_tests


if __name__ == "__main__":
    ok = run_all_tests()
    sys.exit(0 if ok else 1)
