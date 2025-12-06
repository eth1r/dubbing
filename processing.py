import os
import sys
import tempfile
import requests
import httpx
from pathlib import Path
from dotenv import load_dotenv
from openai import OpenAI
from moviepy.editor import VideoFileClip, AudioFileClip
import google.generativeai as genai
from gigachat import GigaChat

# Загружаем переменные
load_dotenv()

# --- Менеджер Прокси ---
class ProxyManager:
    def __init__(self):
        self.proxy = os.getenv("OPENAI_PROXY")
        # Нормализация прокси (добавляем http:// если нет)
        if self.proxy and not self.proxy.startswith(("http://", "https://")):
            self.proxy = f"http://{self.proxy}"
            
        self.original_http = os.environ.get("HTTP_PROXY")
        self.original_https = os.environ.get("HTTPS_PROXY")

    def enable(self):
        if self.proxy:
            os.environ["HTTP_PROXY"] = self.proxy
            os.environ["HTTPS_PROXY"] = self.proxy

    def disable(self):
        if self.proxy:
            if self.original_http: os.environ["HTTP_PROXY"] = self.original_http
            else: os.environ.pop("HTTP_PROXY", None)
            if self.original_https: os.environ["HTTPS_PROXY"] = self.original_https
            else: os.environ.pop("HTTPS_PROXY", None)

proxy_manager = ProxyManager()

# --- Настройка клиентов ---
# Используем прокси из менеджера, он уже нормализован
proxy_url = proxy_manager.proxy 

http_client = None
if proxy_url:
    try:
        # Для новых версий httpx (0.24+)
        http_client = httpx.Client(proxy=proxy_url)
    except TypeError:
        # Для старых версий httpx (<0.24)
        http_client = httpx.Client(proxies=proxy_url)

openai_client = OpenAI(
    api_key=os.getenv("OPENAI_API_KEY"),
    http_client=http_client
)

if os.getenv("GOOGLE_API_KEY"):
    genai.configure(api_key=os.getenv("GOOGLE_API_KEY"), transport='rest')
    gemini_model = genai.GenerativeModel('gemini-2.5-flash') 

GIGACHAT_KEY = os.getenv("GIGACHAT_CREDENTIALS")

# --- Класс Обработчика ---
class VideoDubber:
    def __init__(self, update_callback=None):
        """
        update_callback: функция, которая принимает (msg, percent)
        """
        self.update_callback = update_callback

    def log(self, step, msg, percent):
        print(f"[STEP {step}] {msg}")
        if self.update_callback:
            self.update_callback(msg, percent)

    def process(self, video_path, output_dir):
        video_path = Path(video_path)
        output_dir = Path(output_dir)
        output_dir.mkdir(exist_ok=True)
        
        # Результаты
        final_video_path = output_dir / f"{video_path.stem}_dubbed.mp4"
        cover_path = output_dir / f"{video_path.stem}_cover.png"

        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            
            # 1. Аудио
            self.log("1", "Извлечение аудио...", 10)
            try:
                video = VideoFileClip(str(video_path))
                wav_path = str(temp / "source.wav")
                video.audio.write_audiofile(wav_path, codec='pcm_s16le', verbose=False, logger=None)
                video.close()
            except Exception as e:
                raise Exception(f"Ошибка чтения видео: {e}")

            # 2. Whisper
            self.log("2", "Распознавание речи (Whisper)...", 25)
            with open(wav_path, "rb") as f:
                transcript = openai_client.audio.transcriptions.create(
                    model="whisper-1", file=f, response_format="verbose_json"
                )
            segments = [{'text': s.text.strip(), 'start': s.start, 'end': s.end} for s in transcript.segments]

            # 3. GigaChat
            self.log("3", "Перевод текста (GigaChat)...", 40)
            full_text = "\n".join([s['text'] for s in segments])
            
            try:
                with GigaChat(credentials=GIGACHAT_KEY, verify_ssl_certs=False, scope="GIGACHAT_API_PERS") as giga:
                    response = giga.chat(f"Переведи на русский. Сохрани количество строк и смысл:\n{full_text}")
                    translated_text = response.choices[0].message.content
            except Exception as e:
                print(f"GigaChat Error: {e}")
                translated_text = full_text # Fallback to original
            
            translated_lines = translated_text.strip().split('\n')
            translated_segments = []
            for i, seg in enumerate(segments):
                text = translated_lines[i] if i < len(translated_lines) else seg['text']
                translated_segments.append({'text': text, 'start': seg['start'], 'end': seg['end']})

            # 4. & 5. Gemini + DALL-E (Обложка)
            self.log("4", "Генерация обложки (Gemini + DALL-E)...", 60)
            image_prompt = None
            full_rus = " ".join([s['text'] for s in translated_segments])
            
            # Включаем прокси ОДИН раз для блока генерации
            proxy_manager.enable() 
            try:
                # 4a. Gemini
                try:
                    prompt_resp = gemini_model.generate_content(f"Create a short English DALL-E 3 prompt for a YouTube thumbnail based on: {full_rus[:2000]}")
                    image_prompt = prompt_resp.text.strip()
                except Exception as e:
                    print(f"Gemini Error: {e}")

                # 5a. DALL-E (скачиваем пока прокси включен!)
                if image_prompt:
                    try:
                        resp = openai_client.images.generate(model="dall-e-3", prompt=image_prompt, size="1024x1024")
                        img_url = resp.data[0].url
                        # Скачиваем картинку
                        img_data = requests.get(img_url, proxies={"http": proxy_url, "https": proxy_url} if proxy_url else None).content
                        with open(cover_path, 'wb') as f:
                            f.write(img_data)
                    except Exception as e:
                        print(f"DALL-E Error: {e}")
            finally:
                proxy_manager.disable() # Выключаем прокси

            # 6. TTS
            self.log("6", "Озвучка (OpenAI TTS)...", 85)
            tts_text = " ".join([s['text'] for s in translated_segments])
            
            # OpenAI клиент уже настроен с http_client, прокси тут не нужен глобально
            tts_resp = openai_client.audio.speech.create(model="tts-1", voice="alloy", input=tts_text)
            mp3_path = str(temp / "dub.mp3")
            with open(mp3_path, "wb") as f:
                f.write(tts_resp.content)

            # 7. Сборка
            self.log("7", "Сборка видео (FFmpeg)...", 95)
            
            video_clip = VideoFileClip(str(video_path))
            audio_clip = AudioFileClip(mp3_path)
            
            # Подгонка длины аудио
            if audio_clip.duration > video_clip.duration:
                audio_clip = audio_clip.subclip(0, video_clip.duration)
            else:
                # Если аудио короче, оставляем как есть (или можно замедлить видео)
                pass
                
            final_clip = video_clip.set_audio(audio_clip)
            final_clip.write_videofile(str(final_video_path), codec='libx264', audio_codec='aac', verbose=False, logger=None)
            
            # Явное закрытие ресурсов
            video_clip.close()
            audio_clip.close()
            final_clip.close()

            self.log("Done", "Готово!", 100)
            return str(final_video_path), str(cover_path)