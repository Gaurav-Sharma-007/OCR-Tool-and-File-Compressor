console.log("Editor loaded");
const docImage = document.getElementById('doc-image');
const overlayLayer = document.getElementById('overlay-layer');
const docId = window.location.pathname.split('/').pop();

// Load Data
async function loadOCRData() {
    try {
        const response = await fetch(`/api/view/${docId}`);
        const data = await response.json();
        
        // Render first page for now (multi-page support requires UI tabs)
        if (data.length > 0) {
            const page1 = data[0];
            currentOCRData = page1.ocr; // Store global
            // Update image source to be sure
            docImage.src = `/processed/${docId}/${page1.image}`;
            
            // Wait for image load to get dimensions
            docImage.onload = () => {
                renderBoxes(currentOCRData);
            };
        }
    } catch (e) {
        console.error("Error loading OCR", e);
    }
}

// Start
loadOCRData();

// Coordinate Scaling
function getScale() { 
    // Use natural dimensions for true scaling
    const naturalWidth = docImage.naturalWidth;
    const naturalHeight = docImage.naturalHeight;
    
    // Check if image is loaded
    if (naturalWidth === 0 || naturalHeight === 0) {
        return { x: 1, y: 1 }; // Fallback
    }
    
    // We want to map 0-1000 to Natural Pixels
    // So 1000 normalized = naturalWidth pixels
    // scale.x maps Normalized -> Natural Pixels
    // x_pixel = x_norm * scale.x
    // scale.x = naturalWidth / 1000
    
    return {
        x: naturalWidth / 1000, 
        y: naturalHeight / 1000,
        // Also need display ratio for rendering boxes on screen
        displayRatioX: docImage.width / naturalWidth,
        displayRatioY: docImage.height / naturalHeight
    };
}

// Render Boxes
// Render Boxes (DISABLED by user request)
function renderBoxes(ocrData) {
    overlayLayer.innerHTML = ''; // Clear
    // Imposed boxes are disabled. User must draw manually.
    return; 
}

function editBox(item, boxEl, index) {
    // Create UI container
    const container = document.createElement('div');
    container.className = 'edit-container';
    container.style.position = 'absolute';
    // Position near the box but ensures visibility
    const rect = boxEl.getBoundingClientRect();
    // We append to body to avoid clipping? No, overlayLayer is relative. 
    // Let's stick to overlayLayer but position smartly.
    
    // Actually, simple Input replacement is cleaner for visual seamlessness
    // BUT user wants "AI Prompt".
    
    const input = document.createElement('textarea');
    input.className = 'ocr-input magic-input';
    input.style.top = boxEl.style.top;
    input.style.left = boxEl.style.left;
    input.style.width = boxEl.style.width;
    input.style.height = boxEl.style.height;
    input.placeholder = "Describe change (e.g. 'Replace with Hello')...";
    input.value = item.text || "";
    
    // Add a specialized 'Send to AI' button or just Blur?
    // User asked for delay and premium feel. 
    // Let's assume Enter/Blur triggers it.
    
    overlayLayer.appendChild(input);
    input.focus();
    
    input.onblur = async () => {
        const prompt = input.value;
        if (prompt && prompt !== item.text) {
             // Trigger Magic Edit
             item.magic = true; // Flag for updateRegion
             
             // Premium Feel: Show loading ON the box
             input.style.display = 'none';
             boxEl.classList.add('magic-loading');
             boxEl.innerHTML = '<div class="magic-spinner"></div>';
             
             await updateRegion(item, prompt);
             
             boxEl.classList.remove('magic-loading');
             boxEl.innerHTML = '';
        }
        input.remove();
        item.text = prompt; // Local update
    };
    
    input.onkeydown = (e) => {
        if(e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            input.blur();
        }
    }
}

async function updateRegion(item, newText) {
    const pageImage = docImage.src.split('?')[0].split('/').pop();
    
    // Show Loading
    const loading = document.getElementById('loading-overlay');
    loading.style.display = 'flex';
    
    try {
        let response;
        if (item.magic) {
            // Magic Edit Path
            response = await fetch('/api/magic_edit', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({
                    doc_id: docId,
                    image: pageImage,
                    box: item.box_2d,
                    prompt: newText // Input acts as prompt
                })
            });
        } else {
             response = await fetch('/api/update_region', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({
                    doc_id: docId,
                    image: pageImage,
                    box: item.box_2d,
                    text: newText
                })
            });
        }
        
        if (!response.ok) {
            const errText = await response.text();
            let errMsg = errText;
            try {
                const errJson = JSON.parse(errText);
                if (errJson.error) errMsg = errJson.error;
            } catch(e) {}
            throw new Error(`Server ${response.status}: ${errMsg}`);
        }
        
        // Success
        enableCompareMode();
        
        // Short delay to ensure image flush/cache bust
        setTimeout(() => {
             const currentSrc = docImage.src.split('?')[0];
             docImage.src = `${currentSrc}?t=${new Date().getTime()}`;
             loading.style.display = 'none';
        }, 500);
        
    } catch(e) {
        console.error(e);
        alert("Update failed: " + e.message);
        loading.style.display = 'none';
    }
}

// Comparison Mode logic segregated
function enableCompareMode() {
    if (!isCompareMode) {
        compareBtn.click(); // Reuse click handler for simplicity or direct logic
    } else {
        // Just refresh the view if already in compare mode
        const currentSrc = docImage.src.split('?')[0];
        const filename = currentSrc.split('/').pop();
        const originalUrl = currentSrc.replace(filename, `original_${filename}`);
        originalImage.src = originalUrl;
    }
}

// Add resize listener to re-render boxes
window.addEventListener('resize', () => {
    // Debounce re-render
    loadOCRData();
});

// Download Handlers
const slider = document.getElementById('compression-slider');
const label = document.getElementById('compression-label');
const sizeEstimate = document.getElementById('file-size-estimate');
const downloadBtn = document.getElementById('btn-download');

// Initial Estimate
updateEstimate(0);

slider.oninput = (e) => {
    const val = parseInt(e.target.value);
    updateLabel(val);
    debouncedEstimate(val);
};

downloadBtn.onclick = () => {
    const val = slider.value;
    window.location.href = `/download/${docId}?compression=${val}`;
};

function updateLabel(val) {
    let text = `Original (${val}%)`;
    if (val > 0 && val <= 50) {
        text = `Slightly Compressed (${val}%)`;
    } else if (val > 50) {
        text = `Highly Compressed (${val}%)`;
    }
    label.innerText = text;
}

// Debounce function
let timeout;
function debouncedEstimate(val) {
    clearTimeout(timeout);
    timeout = setTimeout(() => {
        updateEstimate(val);
    }, 500);
}

async function updateEstimate(val) {
    sizeEstimate.innerText = "Est. Size: Calculating...";
    try {
        const response = await fetch(`/api/estimate_size/${docId}?compression=${val}`);
        const data = await response.json();
        if (data.size_str) {
            sizeEstimate.innerText = `Est. Size: ${data.size_str}`;
        }
    } catch (e) {
        console.error(e);
        sizeEstimate.innerText = "Est. Size: Error";
    }
}

// Manual Drawing Mode
let isDrawMode = false;
const drawBtn = document.getElementById('btn-draw-mode');
let startX, startY, isDrawing = false;
let tempBox = null;

// Draw Button Handler
drawBtn.onclick = () => {
    isDrawMode = !isDrawMode;
    if (isDrawMode) {
        drawBtn.classList.add('active');
        document.body.classList.add('draw-mode');
        // Do NOT disable compare mode
    } else {
        drawBtn.classList.remove('active');
        document.body.classList.remove('draw-mode');
    }
};

overlayLayer.addEventListener('mousedown', (e) => {
    if (!isDrawMode || e.target !== overlayLayer) return;
    isDrawing = true;
    const rect = overlayLayer.getBoundingClientRect();
    startX = e.clientX - rect.left;
    startY = e.clientY - rect.top;
    
    // Create temp box
    tempBox = document.createElement('div');
    tempBox.className = 'ocr-box';
    tempBox.style.borderStyle = 'dashed';
    tempBox.style.left = startX + 'px';
    tempBox.style.top = startY + 'px';
    tempBox.style.width = '0px';
    tempBox.style.height = '0px';
    overlayLayer.appendChild(tempBox);
});

overlayLayer.addEventListener('mousemove', (e) => {
    if (!isDrawing) return;
    const rect = overlayLayer.getBoundingClientRect();
    const currentX = e.clientX - rect.left;
    const currentY = e.clientY - rect.top;
    
    const width = currentX - startX;
    const height = currentY - startY;
    
    tempBox.style.width = Math.abs(width) + 'px';
    tempBox.style.height = Math.abs(height) + 'px';
    tempBox.style.left = (width < 0 ? currentX : startX) + 'px';
    tempBox.style.top = (height < 0 ? currentY : startY) + 'px';
});

overlayLayer.addEventListener('mouseup', (e) => {
    if (!isDrawing) return;
    isDrawing = false;
    
    if (tempBox) {
        const style = window.getComputedStyle(tempBox);
        const x_px = parseFloat(style.left);
        const y_px = parseFloat(style.top);
        const w_px = parseFloat(style.width);
        const h_px = parseFloat(style.height);
        
        if (w_px < 5 || h_px < 5) {
            tempBox.remove();
            return; // Too small
        }
        
        const displayWidth = docImage.width;
        const displayHeight = docImage.height;
        
        const ymin = Math.round((y_px / displayHeight) * 1000);
        const xmin = Math.round((x_px / displayWidth) * 1000);
        const ymax = Math.round(((y_px + h_px) / displayHeight) * 1000);
        const xmax = Math.round(((x_px + w_px) / displayWidth) * 1000);
        
        const newItem = {
            box_2d: [ymin, xmin, ymax, xmax],
            text: "" // Empty initially
        };
        
        tempBox.remove();
        
        const box = document.createElement('div');
        box.className = 'ocr-box';
        box.style.top = style.top;
        box.style.left = style.left;
        box.style.width = style.width;
        box.style.height = style.height;
        overlayLayer.appendChild(box);
        
        editBox(newItem, box, -1);
    }
});


const canvasWrapper = document.querySelector('.canvas-wrapper');
let currentOCRData = [];

// Load Data
async function loadOCRData() {
    try {
        const response = await fetch(`/api/view/${docId}`);
        const data = await response.json();
        
        if (data.length > 0) {
            const page1 = data[0];
            currentOCRData = page1.ocr; // Store for re-rendering
            
            docImage.src = `/processed/${docId}/${page1.image}`;
            
            docImage.onload = () => {
                // renderBoxes(currentOCRData);
            };
        }
    } catch (e) {
        console.error("Error loading OCR", e);
    }
}

// Comparison Mode
const compareBtn = document.getElementById('btn-compare');
const originalContainer = document.getElementById('original-container');
const editedContainer = document.getElementById('edited-container');
const originalImage = document.getElementById('doc-image-original');
const labels = document.querySelectorAll('.img-label');

let isCompareMode = false;

// Compare Button Handler
compareBtn.onclick = () => {
    isCompareMode = !isCompareMode;
    if (isCompareMode) {
        compareBtn.classList.add('active');
        canvasWrapper.classList.add('compare-active');
        originalContainer.style.display = 'block'; 
        labels.forEach(l => l.style.display = 'block');
        
        // Load original image
        const currentSrc = docImage.src; 
        const filename = currentSrc.split('/').pop();
        // Construct original path (assumes "original_" prefix convention)
        const originalUrl = currentSrc.replace(filename, `original_${filename}`);
        
        originalImage.src = originalUrl;
        originalImage.onerror = () => {
            originalImage.src = currentSrc; // Fallback
        };
        
        // Re-render boxes to match new 48% width
        setTimeout(() => {
             renderBoxes(currentOCRData);
        }, 100);
        
    } else {
        compareBtn.classList.remove('active');
        canvasWrapper.classList.remove('compare-active');
        originalContainer.style.display = 'none';
        labels.forEach(l => l.style.display = 'none');
        
        // Re-render boxes for full width
        setTimeout(() => {
             renderBoxes(currentOCRData);
        }, 100);
    }
};

// Preview Modal
const modal = document.getElementById('preview-modal');
const previewBtn = document.getElementById('btn-preview-quality');
const closeBtn = document.getElementsByClassName('close-modal')[0];
const previewImg = document.getElementById('preview-image');

previewBtn.onclick = async () => {
    const val = slider.value;
    const pageImage = docImage.src.split('?')[0].split('/').pop(); // "doc_id_page_1.png"
    
    // Show modal with loading state
    modal.style.display = "block";
    previewImg.style.opacity = "0.5";
    
    // Fetch blob
    try {
        const response = await fetch(`/api/preview_compression/${docId}?compression=${val}&image=${pageImage}`);
        if(response.ok) {
            const blob = await response.blob();
            const url = URL.createObjectURL(blob);
            previewImg.src = url;
            previewImg.style.opacity = "1";
        } else {
            alert("Failed to generate preview");
            modal.style.display = "none";
        }
    } catch(e) {
        console.error(e);
        modal.style.display = "none";
    }
}

closeBtn.onclick = () => {
    modal.style.display = "none";
}

window.onclick = (event) => {
    if (event.target == modal) {
        modal.style.display = "none";
    }
}

// Exit Button
document.getElementById('btn-exit').onclick = () => {
    if(confirm("Discard changes and return to home?")) {
        window.location.href = "/";
    }
};



