import logging
import os
import pymysql
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

def need(name):
    value = os.environ.get(name)
    if not value:
        raise RuntimeError("Missing environment variable: " + name)
    return value

AWS_REGION = os.environ.get("AWS_REGION", "ap-south-1")

DB_HOST = need("DB_HOST")
DB_NAME = os.environ.get("DB_NAME", "orderdb")
DB_USER = need("DB_USER")
DB_PASSWORD = need("DB_PASSWORD")

S3_BUCKET = os.environ.get("S3_BUCKET", "")
CLOUDFRONT_DOMAIN = os.environ.get("CLOUDFRONT_DOMAIN", "")
SQS_QUEUE_URL = os.environ.get("SQS_QUEUE_URL", "")
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "")

def get_logger(name, filename):
    log_dir = os.environ.get("LOG_DIR", "/var/log/orderapp")
    os.makedirs(log_dir, exist_ok=True)

    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)

    if not logger.handlers:
        fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

        handlers = [
            logging.FileHandler(os.path.join(log_dir, filename)),
            logging.StreamHandler()
        ]

        for handler in handlers:
            handler.setFormatter(fmt)
            logger.addHandler(handler)

    return logger

def get_db():
    return pymysql.connect(
        host=DB_HOST,
        user=DB_USER,
        password=DB_PASSWORD,
        database=DB_NAME,
        connect_timeout=5,
        cursorclass=pymysql.cursors.DictCursor
    )
