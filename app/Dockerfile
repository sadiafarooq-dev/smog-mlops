FROM public.ecr.aws/lambda/python:3.13
COPY app/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY smog/__init__.py smog/config.py smog/data.py smog/calibrate.py smog/predict.py ${LAMBDA_TASK_ROOT}/smog/
COPY app/handler.py app/index.html ${LAMBDA_TASK_ROOT}/
CMD ["handler.handler"]
