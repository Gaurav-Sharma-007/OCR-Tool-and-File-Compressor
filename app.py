import os
import json
import glob
from flask import Flask, render_template, request, jsonify, send_from_directory
from werkzeug.utils import secure_filename
from dotenv import load_dotenv
from utils.ocr import configure_genai, extract_text_with_position
from utils.image_processing import pdf_to_images, compress_image, apply_text_edit, crop_image, stitch_image
from utils.ai_generation import generate_magic_patch
import shutil

load_dotenv()

app = Flask(__name__)
app.config['UPLOAD_FOLDER'] = 'uploads'
app.config['PROCESSED_FOLDER'] = 'processed'
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024

os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
os.makedirs(app.config['PROCESSED_FOLDER'], exist_ok=True)

# Configure Gemini
api_key = os.getenv("GEMINI_API_KEY")
if api_key:
    configure_genai(api_key)

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No selected file'}), 400
    
    if file:
        try:
            filename = secure_filename(file.filename)
            filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            file.save(filepath)
            
            # Create a folder for this document's pages
            doc_id = os.path.splitext(filename)[0]
            # Ensure doc_id is safe (secure_filename might leave dots or empty if weird)
            if not doc_id:
                doc_id = "doc_" + str(os.urandom(4).hex())
                
            doc_folder = os.path.join(app.config['PROCESSED_FOLDER'], doc_id)
            if os.path.exists(doc_folder):
                try:
                    shutil.rmtree(doc_folder)
                except PermissionError:
                    # Windows file locking can cause this if file is open
                    doc_id = doc_id + "_" + str(os.urandom(2).hex())
                    doc_folder = os.path.join(app.config['PROCESSED_FOLDER'], doc_id)
            
            os.makedirs(doc_folder, exist_ok=True)
            
            # Process file
            image_paths = []
            if filename.lower().endswith('.pdf'):
                image_paths = pdf_to_images(filepath, doc_folder)
            else:
                # Copy image to processed folder as page_1
                ext = os.path.splitext(filename)[1]
                dest_path = os.path.join(doc_folder, f"{doc_id}_page_1{ext}")
                shutil.copy(filepath, dest_path)
                image_paths = [dest_path]
                
            # Run OCR
            pages_data = []
            if api_key:
                for img_path in image_paths:
                    try:
                        ocr_data = extract_text_with_position(img_path)
                    except Exception as ocr_err:
                        print(f"OCR Failed for {img_path}: {ocr_err}")
                        ocr_data = []
                        
                    pages_data.append({
                        'image': os.path.basename(img_path),
                        'ocr': ocr_data
                    })
            else:
                print("Warning: No Gemini API Key found. Skipping OCR.")
                for img_path in image_paths:
                     pages_data.append({'image': os.path.basename(img_path), 'ocr': []})
            
            # Save OCR data to JSON
            json_path = os.path.join(doc_folder, 'data.json')
            with open(json_path, 'w') as f:
                json.dump(pages_data, f)
                
            return jsonify({'message': 'Processed', 'doc_id': doc_id})
            
        except Exception as e:
            import traceback
            traceback.print_exc()
            return jsonify({'error': f"Processing Failed: {str(e)}"}), 500

@app.route('/api/view/<doc_id>')
def get_doc_data(doc_id):
    doc_folder = os.path.join(app.config['PROCESSED_FOLDER'], doc_id)
    json_path = os.path.join(doc_folder, 'data.json')
    if os.path.exists(json_path):
        with open(json_path, 'r') as f:
            data = json.load(f)
        return jsonify(data)
    return jsonify([]), 404

@app.route('/editor/<doc_id>')
def editor(doc_id):
    # Load project data
    doc_folder = os.path.join(app.config['PROCESSED_FOLDER'], doc_id)
    if not os.path.exists(doc_folder):
        return "Document not found", 404
        
    # Get all images
    images = sorted([f for f in os.listdir(doc_folder) if f.lower().endswith(('.png', '.jpg', '.jpeg'))])
    
    return render_template('editor.html', doc_id=doc_id, images=images)

@app.route('/processed/<doc_id>/<filename>')
def processed_file(doc_id, filename):
    return send_from_directory(os.path.join(app.config['PROCESSED_FOLDER'], doc_id), filename)

@app.route('/api/update_region', methods=['POST'])
def update_region():
    data = request.json
    doc_id = data.get('doc_id')
    page_image_name = data.get('image')
    box = data.get('box') # [ymin, xmin, ymax, xmax]
    new_text = data.get('text')
    
    doc_folder = os.path.join(app.config['PROCESSED_FOLDER'], doc_id)
    img_path = os.path.join(doc_folder, page_image_name)
    
    if os.path.exists(img_path):
        # Backup original if not exists
        original_path = os.path.join(doc_folder, f"original_{page_image_name}")
        if not os.path.exists(original_path):
            import shutil
            shutil.copy(img_path, original_path)

        # Update JSON data first to get style information
        json_path = os.path.join(doc_folder, 'data.json')
        style = {} # Default empty style
        if os.path.exists(json_path):
            with open(json_path, 'r') as f:
                pages_data = json.load(f)
            
            # Find and update
            # We need to find the specific page first
            target_page = None
            for page in pages_data:
                if page['image'] == page_image_name:
                    target_page = page
                    break
            
            if target_page:
                found = False
                style = {}
                
                # Try to find existing box
                for item in target_page['ocr']:
                    # Simple box matching check (list equality works for exact lists)
                    if item.get('box_2d') == box:
                        item['text'] = new_text
                        
                        # Extract style if present
                        style = {
                            'font_family': item.get('font_family'),
                            'font_weight': item.get('font_weight'),
                            'text_color': item.get('text_color')
                        }
                        found = True
                        break
                
                if not found:
                    # New item from manual selection
                     target_page['ocr'].append({
                         'box_2d': box,
                         'text': new_text
                     })
                     # Default style for new items (or infer?)
                     # For now style stays empty logic in apply_text_edit handles defaults
                
                # Save JSON
                with open(json_path, 'w') as f:
                    json.dump(pages_data, f)
                
                # Apply edit to image
                doc_folder = os.path.join(app.config['PROCESSED_FOLDER'], doc_id)
                image_path = os.path.join(doc_folder, page_image_name)
                
                # Create Original Backup if first edit
                original_path = os.path.join(doc_folder, f"original_{page_image_name}")
                if not os.path.exists(original_path):
                    shutil.copy2(image_path, original_path)
                    
                apply_text_edit(image_path, box, new_text, style=style)

        return jsonify({'success': True})
    
    return jsonify({'error': 'Image not found'}), 404

@app.route('/api/magic_edit', methods=['POST'])
def magic_edit():
    try:
        print("DEBUG: magic_edit called", flush=True)
        data = request.json
        if not data:
            print("DEBUG: No JSON data received", flush=True)
            return jsonify({'error': 'No JSON data'}), 400
            
        doc_id = data.get('doc_id')
        page_image_name = data.get('image')
        box = data.get('box') # [ymin, xmin, ymax, xmax]
        prompt = data.get('prompt')
        
        doc_folder = os.path.join(app.config['PROCESSED_FOLDER'], doc_id)
        img_path = os.path.join(doc_folder, page_image_name)
        
        if os.path.exists(img_path):
            # Backup
            original_path = os.path.join(doc_folder, f"original_{page_image_name}")
            if not os.path.exists(original_path):
                import shutil
                shutil.copy(img_path, original_path)
                
            # 1. Crop
            crop = crop_image(img_path, box)
            
            # 2. AI Gen (Magic Patch)
            patch = generate_magic_patch(crop, prompt)
            
            # 3. Stitch
            stitch_image(img_path, patch, box)
            
            return jsonify({'success': True})
            
        return jsonify({'error': 'Image not found'}), 404

    except Exception as e:
        import traceback
        error_trace = traceback.format_exc()
        print(f"Magic Edit Error: {e}", flush=True)
        
        # Log to file for inspection
        try:
            with open("debug_error.log", "w") as f:
                f.write(error_trace)
        except:
            pass
            
        return jsonify({'error': f"Server Error: {str(e)}"}), 500

@app.route('/api/estimate_size/<doc_id>')
def estimate_size(doc_id):
    compression = int(request.args.get('compression', 0))
    doc_folder = os.path.join(app.config['PROCESSED_FOLDER'], doc_id)
    
    if not os.path.exists(doc_folder):
        return jsonify({'error': 'Not found'}), 404
        
    images = sorted([f for f in os.listdir(doc_folder) if f.lower().endswith(('.png', '.jpg', '.jpeg'))])
    total_size = 0
    
    # Calculate estimates
    # For speed, we might only compress one sample image if there are many, 
    # but since we only have a few pages, we can do quick check or heuristic
    # Let's compress the first image to checking ratio
    if images:
        sample_path = os.path.join(doc_folder, images[0])
        # We need a temporary compressed file
        import tempfile
        with tempfile.NamedTemporaryFile(suffix='.jpg', delete=False) as tf:
            temp_path = tf.name
        
        try:
            compress_image(sample_path, compression, output_path=temp_path)
            sample_size = os.path.getsize(temp_path)
            total_size = sample_size * len(images)
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)
    
    # Format size
    if total_size < 1024 * 1024:
        size_str = f"{total_size / 1024:.1f} KB"
    else:
        size_str = f"{total_size / (1024 * 1024):.1f} MB"
        
    return jsonify({'size_str': size_str, 'bytes': total_size})

@app.route('/api/preview_compression/<doc_id>')
def preview_compression(doc_id):
    compression = int(request.args.get('compression', 0))
    image_name = request.args.get('image')
    
    doc_folder = os.path.join(app.config['PROCESSED_FOLDER'], doc_id)
    if not os.path.exists(doc_folder):
        return jsonify({'error': 'Not found'}), 404
        
    if not image_name:
         images = sorted([f for f in os.listdir(doc_folder) if f.lower().endswith(('.png', '.jpg', '.jpeg'))])
         if images:
             image_name = images[0]
         else:
             return jsonify({'error': 'No images'}), 404
    
    img_path = os.path.join(doc_folder, image_name)
    if not os.path.exists(img_path):
        return jsonify({'error': 'Image not found'}), 404
    
    # Compress to temp
    import tempfile
    # Use delete=False, then read and delete
    tf = tempfile.NamedTemporaryFile(suffix='.jpg', delete=False)
    temp_path = tf.name
    tf.close()
    
    try:
        compress_image(img_path, compression, output_path=temp_path)
        from flask import send_file
        return send_file(temp_path, mimetype='image/jpeg')
    finally:
        # Cleaning up immediately after return might be tricky with send_file
        # But for low concurrency it might be okay to leave for OS or use a cron
        # Better approach: Read bytes
        pass


@app.route('/download/<doc_id>')
def download_doc(doc_id):
    try:
        compression = int(request.args.get('compression', 0))
    except:
        compression = 0
        
    doc_folder = os.path.join(app.config['PROCESSED_FOLDER'], doc_id)
    
    if not os.path.exists(doc_folder):
        return "Not found", 404

    # Process all images
    images = sorted([f for f in os.listdir(doc_folder) if f.lower().endswith(('.png', '.jpg', '.jpeg'))])
    
    from PIL import Image
    
    output_pdf_path = os.path.join(doc_folder, f"document_c{compression}.pdf")
    
    pil_images = []
    
    import tempfile
    temp_files = []
    
    try:
        for img_name in images:
            img_path = os.path.join(doc_folder, img_name)
            
            # Temporary path for compressed version
            tf = tempfile.NamedTemporaryFile(suffix='.jpg', delete=False)
            temp_path = tf.name
            tf.close()
            temp_files.append(temp_path)
            
            # Compress
            compress_image(img_path, compression, output_path=temp_path)
            pil_images.append(Image.open(temp_path).convert('RGB'))
        
        if pil_images:
            pil_images[0].save(output_pdf_path, save_all=True, append_images=pil_images[1:])
            # Clean up temp files
            for tf in temp_files:
                try:
                    os.remove(tf)
                except:
                    pass
            return send_from_directory(doc_folder, f"document_c{compression}.pdf", as_attachment=True)
    except Exception as e:
        print(f"Download Error: {e}")
        return jsonify({'error': str(e)}), 500
    
    return "Error generating PDF", 500

if __name__ == '__main__':
    app.run(debug=True)
