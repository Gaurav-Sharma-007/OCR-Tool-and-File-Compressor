import fitz  # PyMuPDF
from PIL import Image
import os
import io

def pdf_to_images(pdf_path, output_folder):
    """
    Convert PDF to a list of images using PyMuPDF.
    """
    doc = fitz.open(pdf_path)
    saved_paths = []
    base_name = os.path.splitext(os.path.basename(pdf_path))[0]
    
    for i in range(len(doc)):
        page = doc.load_page(i)
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2)) # 2x zoom for better quality
        
        # Convert to PIL Image
        img_data = pix.tobytes("png")
        image = Image.open(io.BytesIO(img_data))
        
        image_name = f"{base_name}_page_{i+1}.png"
        save_path = os.path.join(output_folder, image_name)
        image.save(save_path, 'PNG')
        saved_paths.append(save_path)
    
    return saved_paths

def compress_image(image_path, compression, output_path=None):
    """
    Compress image based on compression level (0-100).
    0 = Original (Highest Quality)
    100 = Maximum Compression (Lowest Quality)
    """
    img = Image.open(image_path)
    # Convert to RGB if necessary (e.g. for PNGs with alpha)
    if img.mode in ("RGBA", "P"):
        img = img.convert("RGB")
        
    if output_path is None:
        output_path = image_path.replace('.', f'_c{compression}.')
        output_path = os.path.splitext(output_path)[0] + ".jpg"
        
    # Map 0-100 compression to 95-5 quality
    # 0 -> 95
    # 100 -> 5
    quality = int(95 - (compression * 0.9))
    quality = max(5, min(95, quality))
    
    img.save(output_path, 'JPEG', quality=quality)
    return output_path
    
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

def apply_text_edit(image_path, box, new_text, style=None):
    """
    Advanced editing: Inpaint old text, write new text with style matching.
    """
    if style is None:
        style = {}
        
    # 1. Open with OpenCV for inpainting
    img_cv = cv2.imread(image_path)
    if img_cv is None:
        raise FileNotFoundError(f"Image not found at {image_path}")
        
    h, w = img_cv.shape[:2]
    
    ymin, xmin, ymax, xmax = box
    
    # Convert normalized coords to pixels
    abs_ymin = int((ymin / 1000) * h)
    abs_xmin = int((xmin / 1000) * w)
    abs_ymax = int((ymax / 1000) * h)
    abs_xmax = int((xmax / 1000) * w)
    
    print(f"DEBUG_EDIT: Box Normalized: {box}")
    print(f"DEBUG_EDIT: Image Shape: {h}x{w}")
    print(f"DEBUG_EDIT: Edit ROI Pixels: y[{abs_ymin}:{abs_ymax}], x[{abs_xmin}:{abs_xmax}]")
    
    # Pad slighty to include edges of text
    
    # Pad slighty to include edges of text
    pad = 5 # ROI padding
    roi_ymin = max(0, abs_ymin - pad)
    roi_xmin = max(0, abs_xmin - pad)
    roi_ymax = min(h, abs_ymax + pad)
    roi_xmax = min(w, abs_xmax + pad)
    
    # Region of Interest for inpainting
    roi = img_cv[roi_ymin:roi_ymax, roi_xmin:roi_xmax]
    
    # Create mask for text removal
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    
    # Improved Text Masking
    # 1. Otsu thresholding
    blur = cv2.GaussianBlur(gray, (3,3), 0)
    _, mask = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    
    # 2. Dilate so we remove edges properly
    kernel = np.ones((3,3), np.uint8)
    mask = cv2.dilate(mask, kernel, iterations=2)
    
    # Inpaint
    inpainted_roi = cv2.inpaint(roi, mask, 3, cv2.INPAINT_TELEA)
    
    # Place back
    img_cv[roi_ymin:roi_ymax, roi_xmin:roi_xmax] = inpainted_roi
    
    # DEBUG SAVE INTERMEDIATE
    # cv2.imwrite(image_path + ".debug_inpaint.png", img_cv)
    
    # 2. Write new text using PIL
    img_pil = Image.fromarray(cv2.cvtColor(img_cv, cv2.COLOR_BGR2RGB))
    draw = ImageDraw.Draw(img_pil)
    
    print(f"DEBUG: Applied Inpaint. Now drawing text '{new_text}' at {abs_xmin},{abs_ymin}")
    
    # Logic for Style
    box_height = abs_ymax - abs_ymin
    font_size = int(box_height * 0.8) # Heuristic
    
    font_family = style.get('font_family', 'sans').lower()
    font_weight = style.get('font_weight', 'normal').lower()
    text_color_hex = style.get('text_color', '#000000')
    
    # Prepare Font File
    # Map generic names to Windows fonts (Update for Linux/Mac if needed)
    font_file = "arial.ttf" # Default
    if "serif" in font_family:
        font_file = "times.ttf"
        if "bold" in font_weight:
            font_file = "timesbd.ttf"
    elif "mono" in font_family:
        font_file = "cour.ttf" # Courier
        if "bold" in font_weight:
            font_file = "courbd.ttf"
    else: # sans
        if "bold" in font_weight:
            font_file = "arialbd.ttf"
    
    try:
        font = ImageFont.truetype(font_file, size=font_size)
    except OSError:
        # Fallback if font system not standard
        try:
             font = ImageFont.truetype("arial.ttf", size=font_size)
        except:
             font = ImageFont.load_default()
    
    # Check text color format
    if text_color_hex.startswith('#'):
        # Convert hex to RGB tuple
        r = int(text_color_hex[1:3], 16)
        g = int(text_color_hex[3:5], 16)
        b = int(text_color_hex[5:7], 16)
        text_color = (r, g, b)
    else:
        text_color = (0, 0, 0)
        
        
    # Draw Text
    # We aim to center vertically in box, left align horizontally (or infer?)
    # For now, simplistic alignment
    
    draw.text((abs_xmin, abs_ymin), new_text, fill=text_color, font=font)
    
    # Save back
    try:
        img_pil.save(image_path)
        print(f"DEBUG_EDIT: Saved successfully to {image_path}")
        
        # Save a debug copy in the same folder
        debug_path = image_path + ".debug.jpg"
        img_pil.save(debug_path)
        print(f"DEBUG_EDIT: Saved debug copy to {debug_path}")
        
    except Exception as e:
        print(f"DEBUG_EDIT: Error saving image: {e}")
        raise e

def crop_image(image_path, box):
    """
    Crop image to the specified box [ymin, xmin, ymax, xmax] (normalized 0-1000).
    Returns the cropped PIL Image.
    """
    # Use context manager to ensure file is closed
    with Image.open(image_path) as img:
        img.load() # Force load data
        w, h = img.size
        
        ymin, xmin, ymax, xmax = box
        
        abs_ymin = int((ymin / 1000) * h)
        abs_xmin = int((xmin / 1000) * w)
        abs_ymax = int((ymax / 1000) * h)
        abs_xmax = int((xmax / 1000) * w)
        
        # Copy the crop to detach from file
        return img.crop((abs_xmin, abs_ymin, abs_xmax, abs_ymax)).copy()

def stitch_image(original_path, patch_image, box):
    """
    Stitches a patch image back into the original at the specified box.
    """
    # Use context manager and copy to safely handle Windows file locks
    with Image.open(original_path) as src:
        src.load()
        img = src.copy()
        
    w, h = img.size
    ymin, xmin, ymax, xmax = box
    
    abs_ymin = int((ymin / 1000) * h)
    abs_xmin = int((xmin / 1000) * w)
    abs_ymax = int((ymax / 1000) * h)
    abs_xmax = int((xmax / 1000) * w)
    
    # Resize patch to fit exactly if needed
    target_w = abs_xmax - abs_xmin
    target_h = abs_ymax - abs_ymin
    
    if target_w <= 0 or target_h <= 0:
        return False
    
    if patch_image.size != (target_w, target_h):
        patch_image = patch_image.resize((target_w, target_h), Image.LANCZOS)
    
    img.paste(patch_image, (abs_xmin, abs_ymin))
    
    # Save (now safe as 'src' is closed)
    try:
        img.save(original_path)
        return True
    except Exception as e:
        print(f"Stitch Save Error: {e}")
        raise e
