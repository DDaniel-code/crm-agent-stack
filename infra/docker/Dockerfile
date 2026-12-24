FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir -c constraints.txt -e ".[ui]"
EXPOSE 8501
# Default: the console with the API built in, one container and one port.
# Hosts that assign a port pass it as PORT.
CMD ["sh", "-c", "streamlit run app/ui/streamlit_app.py --server.address=0.0.0.0 --server.port=${PORT:-8501} --server.headless=true --browser.gatherUsageStats=false"]
