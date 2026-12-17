FROM python:3.11-slim

# Install system dependencies for OCR, OpenCV, and Pillow
RUN apt-get update && apt-get install -y \
    tesseract-ocr \
    tesseract-ocr-eng \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /app

# Copy requirements and install
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application files
COPY backend/ /app/backend/
COPY frontend/ /app/frontend/
COPY deployment/ /app/deployment/

WORKDIR /app/backend

# Default Hugging Face Space runs on port 7860
ENV PORT=7860
EXPOSE 7860

# Run the FastAPI application using run.py
CMD ["python", "run.py"]
