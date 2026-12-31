FROM public.ecr.aws/lambda/python:3.13
ENV PYTHONDONTWRITEBYTECODE=1 TIKTOKEN_CACHE_DIR=/opt/tokens HOME=/tmp
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && python -c "import tiktoken,urllib.request; tiktoken.get_encoding('cl100k_base'); urllib.request.urlretrieve('https://truststore.pki.rds.amazonaws.com/ap-southeast-1/ap-southeast-1-bundle.pem','/opt/rds.pem')"
COPY app app
COPY data data
CMD ["app.w07.api.handler"]
