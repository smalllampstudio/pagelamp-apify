FROM apify/actor-python-playwright:3.12
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
 && pagelamp setup
COPY src ./src
CMD ["python", "-m", "src"]
