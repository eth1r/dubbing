# AI Dubbing MVP

CLI-приложение для автоматического даббинга (перевода) видео с использованием OpenAI API.

## Возможности

- Извлечение аудио из видео
- Транскрибация с помощью Whisper API (с таймкодами)
- Перевод текста через GPT-4
- Генерация речи через OpenAI TTS
- Объединение с видео (ducking оригинального звука)

## Установка и настройка

### 1. Создание виртуального окружения

```bash
# Windows
python -m venv venv
venv\Scripts\activate

# Linux/Mac
python3 -m venv venv
source venv/bin/activate
```

### 2. Установка зависимостей

```bash
pip install -r requirements.txt
```

### 3. Настройка API ключа

Создайте файл `.env` в корне проекта:

```env
OPENAI_API_KEY=your_api_key_here
```

Получите API ключ на https://platform.openai.com/api-keys

### 4. Проверка FFmpeg

Убедитесь, что FFmpeg установлен в системе:

```bash
ffmpeg -version
```

Если FFmpeg не установлен, скачайте его с https://ffmpeg.org/

## Использование

### Базовое использование

```bash
python main.py path/to/video.mp4
```

### С дополнительными параметрами

```bash
python main.py video.mp4 -o output.mp4 -l Russian -v alloy --original-volume 0.15 --new-volume 1.0
```

### Параметры

- `video_path` (обязательный) - путь к исходному видеофайлу
- `-o, --output` - путь для сохранения результата (по умолчанию: `исходное_имя_dubbed.mp4`)
- `-l, --language` - целевой язык перевода (по умолчанию: `Russian`)
- `-v, --voice` - голос для TTS: `alloy`, `echo`, `fable`, `onyx`, `nova`, `shimmer` (по умолчанию: `alloy`)
- `--original-volume` - громкость оригинального звука 0.0-1.0 (по умолчанию: `0.15`)
- `--new-volume` - громкость нового звука 0.0-1.0 (по умолчанию: `1.0`)

## Примеры

```bash
# Даббинг на русский язык
python main.py video.mp4 -l Russian

# Даббинг на английский с голосом "nova"
python main.py video.mp4 -l English -v nova

# Даббинг с полным отключением оригинального звука
python main.py video.mp4 --original-volume 0.0
```

## Структура проекта

```
ai-dubbing-mvp/
├── main.py              # Основной скрипт
├── requirements.txt     # Зависимости Python
├── .env                 # API ключи (создайте вручную)
└── README.md           # Документация
```

## Примечания

- Для работы требуется активный API ключ OpenAI
- Обработка может занять некоторое время в зависимости от длины видео
- Убедитесь, что у вас достаточно квоты API для использования Whisper, GPT-4 и TTS

