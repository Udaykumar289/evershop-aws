FROM public.ecr.aws/lambda/python:3.12

# Amazon Linux 2023 packages ClamAV as versioned package names.
RUN dnf install -y clamav1.5 clamav1.5-freshclam \
    && dnf clean all

COPY scanner.py ${LAMBDA_TASK_ROOT}/scanner.py

CMD ["scanner.lambda_handler"]
