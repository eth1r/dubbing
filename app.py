import os
import threading
import uuid
import time
from flask import Flask, render_template, request, jsonify, send_from_directory
from processing import VideoDubber

app = Flask(__name__)
UPLOAD_FOLDER = 'uploads'
OUTPUT_FOLDER = 'outputs'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(OUTPUT_FOLDER, exist_ok=True)

# Глобальное хранилище задач (в памяти)
# Формат: {'task_id': {'status': 'processing', 'progress': 10, 'message': '...', 'result_video': None}}
TASKS = {}

def background_worker(task_id, file_path):
    """Функция, которая работает в отдельном потоке"""
    def update_progress(msg, percent):
        TASKS[task_id]['message'] = msg
        TASKS[task_id]['progress'] = percent

    try:
        dubber = VideoDubber(update_callback=update_progress)
        video_path, cover_path = dubber.process(file_path, OUTPUT_FOLDER)
        
        TASKS[task_id]['status'] = 'done'
        TASKS[task_id]['progress'] = 100
        TASKS[task_id]['result_video'] = os.path.basename(video_path)
        TASKS[task_id]['result_cover'] = os.path.basename(cover_path)
        
    except Exception as e:
        TASKS[task_id]['status'] = 'error'
        TASKS[task_id]['message'] = str(e)
        print(f"Error in worker: {e}")

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/upload', methods=['POST'])
def upload_file():
    if 'video' not in request.files:
        return jsonify({'error': 'No file'}), 400
    
    file = request.files['video']
    if file.filename == '':
        return jsonify({'error': 'No filename'}), 400

    # Сохраняем файл
    task_id = str(uuid.uuid4())
    save_path = os.path.join(UPLOAD_FOLDER, f"{task_id}_{file.filename}")
    file.save(save_path)

    # Создаем запись задачи
    TASKS[task_id] = {
        'status': 'queued',
        'progress': 0,
        'message': 'Запуск...',
        'result_video': None
    }

    # Запускаем поток
    thread = threading.Thread(target=background_worker, args=(task_id, save_path))
    thread.start()

    return jsonify({'task_id': task_id})

@app.route('/status/<task_id>')
def get_status(task_id):
    return jsonify(TASKS.get(task_id, {'status': 'not_found'}))

@app.route('/download/<filename>')
def download_file(filename):
    return send_from_directory(OUTPUT_FOLDER, filename)

if __name__ == '__main__':
    app.run(debug=True, port=5000)