import json
import time
import boto3

from common import (
    AWS_REGION,
    SNS_TOPIC_ARN,
    SQS_QUEUE_URL,
    get_db,
    get_logger
)

log = get_logger("worker", "worker.log")

sqs = boto3.client("sqs", region_name=AWS_REGION)
sns = boto3.client("sns", region_name=AWS_REGION)


def process(body):
    order = json.loads(body)
    order_id = order["order_id"]

    db = get_db()

    try:
        with db.cursor() as cur:
            cur.execute(
                "UPDATE orders SET status='PROCESSED', processed_at=NOW() "
                "WHERE order_id=%s",
                (order_id,)
            )
        db.commit()
    finally:
        db.close()

    text = (
        "Order #%s is confirmed.\nCustomer: %s (%s)\nTotal: Rs. %s"
        % (
            order_id,
            order["customer_name"],
            order["customer_email"],
            order["total_amount"]
        )
    )

    sns.publish(
        TopicArn=SNS_TOPIC_ARN,
        Subject="Order #%s confirmed" % order_id,
        Message=text
    )

    log.info("Order %s processed and SNS notification sent", order_id)


def main():
    log.info("Worker started. Polling %s", SQS_QUEUE_URL)

    while True:
        try:
            response = sqs.receive_message(
                QueueUrl=SQS_QUEUE_URL,
                MaxNumberOfMessages=5,
                WaitTimeSeconds=20
            )

            for msg in response.get("Messages", []):
                try:
                    process(msg["Body"])

                    sqs.delete_message(
                        QueueUrl=SQS_QUEUE_URL,
                        ReceiptHandle=msg["ReceiptHandle"]
                    )

                except Exception:
                    log.exception(
                        "ERROR: failed to process message %s",
                        msg["MessageId"]
                    )

        except Exception:
            log.exception("ERROR: could not poll SQS")
            time.sleep(10)


if __name__ == "__main__":
    main()
