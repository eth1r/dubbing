import os
import sys
import argparse
import tempfile
import time
import requests
import httpx
from pathlib import Path
from dotenv import load_dotenv

# 1. Загрузка переменных
load_dotenv()

# 2. Импорты AI библиотек
from openai import OpenAI
from moviepy.editor import VideoFileClip, AudioFileClip, CompositeAudioClip
import google.generativeai as genai
from gigachat import GigaChat

# ==========================================
# УТИЛИТА ДЛЯ ПРОКСИ
# ==========================================
class ProxyManager:
    """Включает прокси только для Gemini, чтобы не ломать GigaChat"""
    def __init__(self):
        self.proxy = os.getenv("OPENAI_PROXY")
        self.original_http = os.environ.get("HTTP_PROXY")
        self.original_https = os.environ.get("HTTPS_PROXY")

    def enable(self):
        if self.proxy:
            os.environ["HTTP_PROXY"] = self.proxy
            os.environ["HTTPS_PROXY"] = self.proxy

    def disable(self):
        # Удаляем настройки прокси, восстанавливаем исходные если были
        if self.proxy:
            if self.original_http: os.environ["HTTP_PROXY"] = self.original_http
            else: os.environ.pop("HTTP_PROXY", None)
            
            if self.original_https: os.environ["HTTPS_PROXY"] = self.original_https
            else: os.environ.pop("HTTPS_PROXY", None)

proxy_manager = ProxyManager()

# ==========================================
# НАСТРОЙКА КЛИЕНТОВ
# ==========================================

# 1. OpenAI (Настраиваем прокси явно через http_client, не трогая глобальные переменные)
proxy_url = os.getenv("OPENAI_PROXY")
http_client = httpx.Client(proxy=proxy_url) if proxy_url else None
openai_client = OpenAI(
    api_key=os.getenv("OPENAI_API_KEY"),
    http_client=http_client
)

# 2. Google Gemini
# Используем transport='rest', прокси будем "подсовывать" перед вызовом
if not os.getenv("GOOGLE_API_KEY"):
    print("[ERROR] Не найден GOOGLE_API_KEY")
    sys.exit(1)
genai.configure(api_key=os.getenv("GOOGLE_API_KEY"), transport='rest')
# Пробуем 1.5-flash, она самая актуальная. Если не пойдет - сменим на 'gemini-pro'
gemini_model = genai.GenerativeModel('gemini-2.5-flash')

# 3. GigaChat
GIGACHAT_KEY = os.getenv("GIGACHAT_CREDENTIALS")
if not GIGACHAT_KEY:
    print("[ERROR] Не найден GIGACHAT_CREDENTIALS")
    sys.exit(1)

# ==========================================
# ЛОГИКА
# ==========================================

def log_step(step: str, msg: str):
    print(f"\n[STEP {step}] {msg}")

def log_info(msg: str):
    print(f"  ➜ {msg}")

def extract_audio(video_path: str, output_path: str):
    log_step("1", f"Извлечение аудио из {Path(video_path).name}")
    try:
        video = VideoFileClip(video_path)
        video.audio.write_audiofile(output_path, codec='pcm_s16le', verbose=False, logger=None)
        video.close()
        log_info("Аудио извлечено")
        return output_path
    except Exception as e:
        print(f"[ERROR] Ошибка MoviePy: {e}")
        raise

def transcribe_openai(audio_path: str):
    log_step("2", "OpenAI Whisper: Транскрибация...")
    with open(audio_path, "rb") as f:
        transcript = openai_client.audio.transcriptions.create(
            model="whisper-1", 
            file=f, 
            response_format="verbose_json",
            timestamp_granularities=["segment"]
        )
    segments = []
    if hasattr(transcript, 'segments'):
        for s in transcript.segments:
            segments.append({'text': s.text.strip(), 'start': s.start, 'end': s.end})
    else:
        segments.append({'text': transcript.text, 'start': 0.0, 'end': 0.0})
    log_info(f"Распознано {len(segments)} фрагментов")
    return segments

def translate_gigachat(segments: list, target_lang="Russian"):
    log_step("3", f"GigaChat: Перевод на {target_lang}...")
    
    # ВАЖНО: Прокси здесь ВЫКЛЮЧЕН глобально, GigaChat пойдет напрямую
    full_text = "\n".join([s['text'] for s in segments])
    prompt = f"Переведи на {target_lang}. Сохрани структуру строк.\n\n{full_text}"

    try:
        # Используем scope='GIGACHAT_API_PERS' как в твоем успешном тесте
        with GigaChat(credentials=GIGACHAT_KEY, verify_ssl_certs=False, scope="GIGACHAT_API_PERS") as giga:
            response = giga.chat(prompt)
            translated_text = response.choices[0].message.content
            
        translated_lines = translated_text.strip().split('\n')
        
        result_segments = []
        for i, segment in enumerate(segments):
            text = segment['text']
            if i < len(translated_lines) and translated_lines[i].strip():
                text = translated_lines[i].strip().replace('"', '')
            result_segments.append({'text': text, 'start': segment['start'], 'end': segment['end']})
            
        log_info("Перевод GigaChat получен (БЕЗ ПРОКСИ)")
        return result_segments
    except Exception as e:
        print(f"[ERROR] Ошибка GigaChat: {e}")
        return segments 

def create_cover_prompt_gemini(full_text: str):
    log_step("4", "Google Gemini: Генерация идеи для обложки...")
    
    prompt = f"Analyze this text and write a short English PROMPT for DALL-E 3 to create a YouTube thumbnail: {full_text[:2000]}"
    
    # ВАЖНО: Включаем прокси ТОЛЬКО для этого вызова
    proxy_manager.enable()
    try:
        response = gemini_model.generate_content(prompt)
        image_prompt = response.text.strip()
        log_info(f"Идея: {image_prompt[:50]}...")
        return image_prompt
    except Exception as e:
        print(f"[ERROR] Ошибка Gemini: {e}")
        return None
    finally:
        # Выключаем прокси сразу после, чтобы не мешать другим
        proxy_manager.disable()

def generate_image_dalle(prompt: str, save_path: str):
    log_step("5", "OpenAI DALL-E 3: Рисование обложки...")
    try:
        response = openai_client.images.generate(
            model="dall-e-3", prompt=prompt, size="1024x1024", quality="standard", n=1
        )
        url = response.data[0].url
        img_data = requests.get(url).content
        with open(save_path, 'wb') as f:
            f.write(img_data)
        log_info(f"Обложка сохранена: {save_path}")
    except Exception as e:
        print(f"[ERROR] Ошибка DALL-E: {e}")

def generate_tts_openai(segments: list, save_path: str, voice="alloy"):
    log_step("6", "OpenAI TTS: Озвучка...")
    full_text = " ".join([s['text'] for s in segments])
    response = openai_client.audio.speech.create(
        model="tts-1", voice=voice, input=full_text
    )
    with open(save_path, "wb") as f:
        f.write(response.content)
    log_info("Аудио сгенерировано")
    return save_path

def merge_video(video_path, audio_path, output_path):
    log_step("7", "Сборка финального видео...")
    video = VideoFileClip(video_path)
    new_audio = AudioFileClip(audio_path)
    if new_audio.duration > video.duration:
        new_audio = new_audio.subclip(0, video.duration)
    final_video = video.set_audio(new_audio)
    final_video.write_videofile(output_path, codec='libx264', audio_codec='aac', verbose=False, logger=None)
    video.close()
    new_audio.close()
    final_video.close()
    log_info(f"Готово: {output_path}")

def main():
    parser = argparse.ArgumentParser(description="Multi-Model AI Dubbing")
    parser.add_argument("video_path", help="Путь к видеофайлу")
    args = parser.parse_args()
    
    video_path = Path(args.video_path)
    if not video_path.exists():
        print("Файл не найден!")
        sys.exit(1)
        
    output_dir = Path("outputs")
    output_dir.mkdir(exist_ok=True)
    start_time = time.time()
    
    with tempfile.TemporaryDirectory() as temp_dir:
        temp = Path(temp_dir)
        try:
            wav_path = extract_audio(str(video_path), str(temp / "source.wav"))
            segments = transcribe_openai(wav_path)
            
            # GigaChat должен сработать, т.к. прокси выключен
            translated_segments = translate_gigachat(segments)
            full_rus_text = " ".join([s['text'] for s in translated_segments])
            
            # Gemini должен сработать, т.к. прокси включается внутри функции
            cover_prompt = create_cover_prompt_gemini(full_rus_text)
            
            if cover_prompt:
                generate_image_dalle(cover_prompt, str(output_dir / f"{video_path.stem}_cover.png"))
            
            mp3_path = generate_tts_openai(translated_segments, str(temp / "dub.mp3"))
            merge_video(str(video_path), mp3_path, str(output_dir / f"{video_path.stem}_dubbed.mp4"))
            
            print(f"\n✅ УСПЕХ! Время: {round(time.time() - start_time, 2)} сек")
        except Exception as e:
            print(f"\n[CRITICAL ERROR] {e}")

if __name__ == "__main__":
    main()