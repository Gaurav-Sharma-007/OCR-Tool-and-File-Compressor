import os
import sys
from utils.image_processing import apply_text_edit

# Path to the specific image we found
doc_folder = r"e:/OCR tool - antigravity/processed/Black_and_Blue_Dark_ProfessionalBusiness_Services_LinkedIn_Article_Cover_Image_1"
image_name = "Black_and_Blue_Dark_ProfessionalBusiness_Services_LinkedIn_Article_Cover_Image_1_page_1.png"
image_path = os.path.join(doc_folder, image_name)

# Test Box (Arbitrary or approximate - normalized 0-1000)
# Let's say top left corner
box = [100, 100, 200, 400] # ymin, xmin, ymax, xmax
new_text = "TEST_EDIT"

if not os.path.exists(image_path):
    print(f"Error: {image_path} does not exist")
    sys.exit(1)

print(f"Testing edit on {image_path}")
try:
    apply_text_edit(image_path, box, new_text)
    print("Success: apply_text_edit returned without error")
except Exception as e:
    print(f"Failed: {e}")
    import traceback
    traceback.print_exc()
