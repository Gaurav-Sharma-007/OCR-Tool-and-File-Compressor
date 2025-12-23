import json
import google.generativeai as genai
from PIL import Image, ImageDraw, ImageFont
import io
import cv2
import numpy as np

def get_smart_background_color(pil_image):
    """
    Calculates the median color of the image border to use as a fill.
    """
    # Ensure RGB
    if pil_image.mode != 'RGB':
        pil_image = pil_image.convert('RGB')
        
    arr = np.array(pil_image)
    if len(arr.shape) == 2: arr = cv2.cvtColor(arr, cv2.COLOR_GRAY2RGB)
    
    try:
        # Get borders
        top = arr[0, :, :]
        bottom = arr[-1, :, :]
        left = arr[:, 0, :]
        right = arr[:, -1, :]
        # Combine
        borders = np.vstack((top, bottom, left, right))
        # Median
        median_color = np.median(borders, axis=0).astype(int)
        return tuple(median_color)
    except Exception as e:
        print(f"Error in smart bg: {e}")
        return (0, 0, 0) # Fallback black

def get_text_metrics_projection(pil_image, bg_color):
    """
    Uses Projection Profiles to find the text line.
    """
    try:
        # Ensure RGB for consistency
        if pil_image.mode != 'RGB':
            pil_image = pil_image.convert('RGB')
            
        # 1. Preprocess
        img_cv = np.array(pil_image)
        if len(img_cv.shape) == 3:
            gray = cv2.cvtColor(img_cv, cv2.COLOR_RGB2GRAY)
        else:
            gray = img_cv
            
        # Check if light on dark or dark on light
        # Compare bg luminance
        if len(bg_color) >= 3:
            bg_lum = 0.299*bg_color[0] + 0.587*bg_color[1] + 0.114*bg_color[2]
        else:
            bg_lum = 0

        if bg_lum < 128: # Dark background (Light text)
            ret, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        else: # Light background (Dark text)
            ret, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

        # 2. Horizontal Projection (Y - Height)
        proj_y = np.sum(binary, axis=1)
        
        # Find rows with content
        rows = np.where(proj_y > (binary.shape[1] * 0.05))[0] 
        
        if len(rows) == 0:
            # Fallback
            diff = np.linalg.norm(img_cv[:,:,:3] - np.array(bg_color)[:3], axis=2)
            binary = (diff > 40).astype(np.uint8) * 255
            proj_y = np.sum(binary, axis=1)
            rows = np.where(proj_y > 0)[0]
        
        if len(rows) == 0:
            h, w = img_cv.shape[:2]
            return 0, int(h*0.25), w, int(h*0.5)
            
        y_min = rows[0]
        y_max = rows[-1]
        height = y_max - y_min
        
        # 3. Vertical Projection (X - Width) WITHIN the Y-band
        roi = binary[y_min:y_max+1, :]
        proj_x = np.sum(roi, axis=0)
        cols = np.where(proj_x > 0)[0]
        
        if len(cols) == 0:
            x_min = 0
            width = binary.shape[1]
        else:
            x_min = cols[0]
            width = cols[-1] - cols[0]
            
        return x_min, y_min, width, height, binary
    except Exception as e:
        print(f"Error in metrics: {e}")
        w, h = pil_image.size
        # Fallback mask is center rect
        mask = np.zeros((h, w), dtype=np.uint8)
        cv2.rectangle(mask, (int(w*0.25), int(h*0.25)), (int(w*0.75), int(h*0.75)), 255, -1)
        return 0, int(h*0.25), w, int(h*0.5), mask

def get_text_color_from_mask(pil_image, binary_mask):
    """
    Samples the image using the binary mask to find the representative text color.
    Returns (r, g, b).
    """
    try:
        # Ensure RGB
        if pil_image.mode != 'RGB':
            pil_image = pil_image.convert('RGB')
            
        arr = np.array(pil_image)
        
        # Erode mask to sample only core pixels (avoiding light anti-aliased edges)
        kernel = np.ones((2,2), np.uint8)
        core_mask = cv2.erode(binary_mask, kernel, iterations=1)
        
        # If erosion kills it, fallback to original mask
        if cv2.countNonZero(core_mask) == 0:
            core_mask = binary_mask
            
        # Mask > 0 are the text pixels
        text_pixels = arr[core_mask > 0]
        
        if len(text_pixels) == 0:
            return (0, 0, 0) # Fallback Black
            
        # Median color of text pixels is robust against outliers
        median_color = np.median(text_pixels, axis=0).astype(int)
        return tuple(median_color)
    except Exception as e:
        print(f"Color Sample Error: {e}")
        return (0, 0, 0)

def add_noise_and_blur(pil_image, intensity=0.02):
    """
    Adds Gaussian Noise and Blur to match scanned document feel.
    """
    try:
        arr = np.array(pil_image).astype(float) / 255.0
        
        # Noise
        noise = np.random.normal(0, intensity, arr.shape)
        noisy = arr + noise
        noisy = np.clip(noisy, 0, 1.0)
        
        # Convert back
        noisy_uint8 = (noisy * 255).astype(np.uint8)
        
        # Blur (Softens the crisp font edges)
        # Use cv2 for control
        blurred = cv2.GaussianBlur(noisy_uint8, (3, 3), 0.5)
        
        return Image.fromarray(blurred)
    except Exception as e:
        print(f"Noise Error: {e}")
        return pil_image

def get_stroke_width(binary_mask):
    """
    Estimates the stroke width of text in a binary mask (text is non-zero).
    Uses Distance Transform.
    """
    try:
        # Distance transform: value = distance to nearest zero pixel
        dist = cv2.distanceTransform(binary_mask, cv2.DIST_L2, 5)
        
        # We care about the " ridges" (centers of strokes).
        vals = dist[dist > 0] # Check ALL metrics, not just those > 1.0 (which fails for thin text)
        if len(vals) == 0: return 1.0
        
        # The values represent radius (half-width).
        # So width ~ 2 * median_radius
        # We use percentiles to be robust against thin noise
        radius = np.percentile(vals, 95) # 95th percentile to capture the thickness of the main stems
        return radius * 2.0
    except Exception as e:
        print(f"Stroke Width Error: {e}")
        return 1.0

def generate_magic_patch(image, prompt):
    """
    Generates a replacement patch.
    """
    # Ensure RGB
    if image.mode != 'RGB':
        image = image.convert('RGB')
        
    w_img, h_img = image.size
    bg_color = get_smart_background_color(image)
    
    # 1. Analyze with Gemini for STYLE only
    system_prompt = """
    Analyze the crop.
    Output JSON:
    {{
        "original_text": "text content",
        "font_category": "sans" | "serif" | "mono",
        "font_weight": "bold" | "normal"
    }}
    """
    model = genai.GenerativeModel('gemini-2.0-flash-exp')
    try:
        response = model.generate_content([system_prompt, image])
        text_resp = response.text.replace("```json","").replace("```","")
        specs = json.loads(text_resp)
    except Exception as e:
        print(f"AI Gen Error: {e}")
        specs = {"original_text": "", "font_category": "sans", "font_weight": "normal"}
        
    # Get Metrics AND Mask
    orig_x, orig_y, orig_w, orig_h, mask = get_text_metrics_projection(image, bg_color)
    
    # Sample actual color from the original text pixels
    measured_color = get_text_color_from_mask(image, mask)
    
    # Measure Target Stroke Width from Original
    target_stroke_width = get_stroke_width(mask)
    print(f"DEBUG: Target Stroke Width: {target_stroke_width}")

    
    # Validation
    if orig_h < 8: 
        orig_h = int(h_img * 0.6)
        orig_y = (h_img - orig_h) // 2
        orig_x = int(w_img * 0.05)
        
    # Cap Height Logic
    original_text = specs.get('original_text', '')
    has_descenders = any(c in 'gjpqy,' for c in original_text)
    
    if has_descenders:
        target_cap_height = int(orig_h * 0.75) 
    else:
        target_cap_height = orig_h
        
    # Inpainting Logic to preserve background texture
    # 1. Convert mask to uint8
    if mask is None:
        mask = np.zeros((h_img, w_img), dtype=np.uint8)
        
    # 2. Dilate mask to cover anti-aliasing pixels
    kernel = np.ones((3,3), np.uint8)
    dilated_mask = cv2.dilate(mask, kernel, iterations=2)
    
    # 3. Inpaint
    img_cv = np.array(image) # RGB
    if len(img_cv.shape) == 2: img_cv = cv2.cvtColor(img_cv, cv2.COLOR_GRAY2RGB)
    
    clean_bg_cv = cv2.inpaint(img_cv, dilated_mask, 3, cv2.INPAINT_TELEA)
    
    # 4. Create PIL Image from clean background
    new_img = Image.fromarray(clean_bg_cv)
    draw = ImageDraw.Draw(new_img)
    
    font_cat = specs.get('font_category', 'sans')
    font_wt = specs.get('font_weight', 'normal')
    
    try:
        if 'serif' in font_cat: 
            font_name = "timesbd.ttf" if font_wt == 'bold' else "times.ttf"
        elif 'mono' in font_cat: 
            font_name = "courbd.ttf" if font_wt == 'bold' else "cour.ttf"
        else: 
            font_name = "arialbd.ttf" if font_wt == 'bold' else "arial.ttf"
    except:
        font_name = "arial.ttf"
        
    # Font Size Loop
    font_size = target_cap_height
    font = ImageFont.load_default()
    
    for _ in range(3): 
        try: font = ImageFont.truetype(font_name, font_size)
        except: break
        
        bbox = draw.textbbox((0,0), "H", font=font)
        cap_h = bbox[3] - bbox[1]
        
        if cap_h == 0: break
        
        factor = target_cap_height / cap_h
        if 0.95 < factor < 1.05: break 
        
        font_size = int(font_size * factor)
        
    # Stroke Width Compensation
    # Measure the stroke width of our CHOSEN font at this size
    try:
        # Create temp mask for one letter
        temp_txt = Image.new('L', (100, 100), 0)
        d_temp = ImageDraw.Draw(temp_txt)
        d_temp.text((10, 10), "H", font=font, fill=255)
        temp_mask = np.array(temp_txt)
        current_stroke_width = get_stroke_width(temp_mask)
        print(f"DEBUG: Font Stroke Width: {current_stroke_width}")
        
        delta = target_stroke_width - current_stroke_width
        
        # Round UP to ensure at least 1px if delta > 0.
        extra_stroke = 0
        if delta > 0:
            extra_stroke = int(math.ceil(delta / 2.0))
            
    except:
        extra_stroke = 0
        
    # Render Position
    bbox_H = draw.textbbox((0,0), "H", font=font)
    padding_top = bbox_H[1] 
    
    draw_y = orig_y - padding_top
    
    bbox_new = draw.textbbox((0,0), prompt, font=font)
    padding_x = bbox_new[0]
    draw_x = orig_x - padding_x
    
    # Draw with Measured Color AND Calculated Stroke Width
    draw.text((draw_x, draw_y), prompt, fill=measured_color, font=font, stroke_width=extra_stroke, stroke_fill=measured_color)
    
    # Apply Post-Processing (Noise + Blur)
    final_img = add_noise_and_blur(new_img, intensity=0.015)
    
    return final_img
