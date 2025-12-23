import google.generativeai as genai
import os
import json
from PIL import Image

def configure_genai(api_key):
    genai.configure(api_key=api_key)

def extract_text_with_position(image_path):
    """
    Uses Gemini to extract text and bounding boxes.
    Returns a list of dicts: {'text': str, 'box_2d': [ymin, xmin, ymax, xmax]}
    """
    model = genai.GenerativeModel('gemini-2.0-flash-exp')
    
    img = Image.open(image_path)
    
    prompt = """
    Perform accurate OCR on this document.
    Return a valid JSON array where each object represents a detected text line or word block.
    
    CRITICAL INSTRUCTIONS:
    1. "box_2d": Must be TIGHT bounding boxes [ymin, xmin, ymax, xmax] normalized to 1000x1000.
    2. "text": Exact text inside the box.
    3. Do NOT merge distinct columns or widely separated text into one box.
    4. Detect font properties best effort.
    
    JSON fields required per object:
    - "text": str
    - "box_2d": [int, int, int, int]
    - "font_family": "serif" | "sans" | "mono"
    - "font_weight": "bold" | "normal"
    - "text_color": hex string
    
    Example output format:
    [
      {"text": "Hello World", "box_2d": [100, 100, 200, 500], "font_family": "sans", "font_weight": "bold", "text_color": "#000000"}
    ]
    Return ONLY valid JSON.
    """
    
    try:
        response = model.generate_content([prompt, img])
        text_resp = response.text.strip()
        
        # Clean up markdown
        if text_resp.startswith("```"):
            lines = text_resp.split('\n')
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            text_resp = "\n".join(lines)
            
        data = json.loads(text_resp)
        return data
    except Exception as e:
        print(f"Error in Gemini OCR: {e}")
        # Debug: print raw response if possible
        try:
             print(f"Raw Response: {response.text}")
        except:
             pass
        return []
