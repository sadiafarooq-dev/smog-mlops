FROM public.ecr.aws/lambda/python:3.13
COPY app/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY smog/*.py ${LAMBDA_TASK_ROOT}/smog/
COPY app/handler.py app/index.html app/style.css app/app.js app/text.js app/speedtests.json app/evidence.json app/sw.js app/manifest.json app/icon-192.png app/icon-512.png app/clearsky.apk ${LAMBDA_TASK_ROOT}/
CMD ["handler.handler"]
