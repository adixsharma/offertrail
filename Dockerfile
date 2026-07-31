FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Runs the web app and the daily scout in one process. Without a profile.toml
# mounted in, it falls back to profile.example.toml and scores jobs for a
# fictional person — bind-mount your own to make it useful.
EXPOSE 8000
CMD ["python", "offertrail.py", "start", "--host", "0.0.0.0", "--port", "8000"]
