import json
import mimetypes
import os
import uuid
import boto3
//gg
from flask import Flask, flash, redirect, render_template, request, url_for

from common import (
    AWS_REGION,
    CLOUDFRONT_DOMAIN,
    S3_BUCKET,
    SQS_QUEUE_URL,
    get_db,
    get_logger
)

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET", "change-me")
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

log = get_logger("orderapp", "app.log")

# AWS credentials are obtained automatically from the EC2 IAM role.
s3 = boto3.client("s3", region_name=AWS_REGION)
sqs = boto3.client("sqs", region_name=AWS_REGION)


def query(sql, args=()):
    db = get_db()
    try:
        with db.cursor() as cur:
            cur.execute(sql, args)
            return cur.fetchall()
    finally:
        db.close()


@app.route("/health")
def health():
    return {"status": "ok"}


@app.route("/")
def index():
    try:
        products = query(
            "SELECT product_id, name, price, image_key "
            "FROM products ORDER BY product_id"
        )
    except Exception:
        log.exception("ERROR: could not read products from RDS")
        return "Database error. Check application log.", 500

    return render_template(
        "index.html",
        products=products,
        cdn=CLOUDFRONT_DOMAIN
    )


@app.route("/order", methods=["POST"])
def place_order():
    name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip().lower()

    try:
        product_id = int(request.form.get("product_id", ""))
        quantity = int(request.form.get("quantity", "1"))
    except ValueError:
        flash("Invalid product or quantity.", "error")
        return redirect(url_for("index"))

    if not name or "@" not in email or not 1 <= quantity <= 10:
        flash(
            "Please enter a name, a valid email and a quantity from 1 to 10.",
            "error"
        )
        return redirect(url_for("index"))

    db = get_db()

    try:
        with db.cursor() as cur:
            cur.execute(
                "SELECT price FROM products WHERE product_id=%s",
                (product_id,)
            )

            product = cur.fetchone()

            if not product:
                flash("Product not found.", "error")
                return redirect(url_for("index"))

            cur.execute(
                "INSERT INTO customers (full_name, email) VALUES (%s, %s) "
                "ON DUPLICATE KEY UPDATE full_name=%s, "
                "customer_id=LAST_INSERT_ID(customer_id)",
                (name, email, name)
            )

            customer_id = cur.lastrowid
            total = product["price"] * quantity

            cur.execute(
                "INSERT INTO orders "
                "(customer_id, product_id, quantity, total_amount) "
                "VALUES (%s, %s, %s, %s)",
                (customer_id, product_id, quantity, total)
            )

            order_id = cur.lastrowid

        db.commit()

    except Exception:
        db.rollback()
        log.exception("ERROR: order could not be saved in RDS")
        flash("Sorry, the order could not be saved.", "error")
        return redirect(url_for("index"))

    finally:
        db.close()

    message = {
        "order_id": order_id,
        "customer_name": name,
        "customer_email": email,
        "total_amount": str(total)
    }

    try:
        if not SQS_QUEUE_URL:
            raise RuntimeError("SQS_QUEUE_URL is not configured")

        sqs.send_message(
            QueueUrl=SQS_QUEUE_URL,
            MessageBody=json.dumps(message)
        )

        log.info("Order %s saved in RDS and sent to SQS", order_id)
        flash(
            "Order #%s received. It is being processed." % order_id,
            "ok"
        )

    except Exception:
        log.exception(
            "ERROR: order %s saved but SQS send failed",
            order_id
        )
        flash(
            "Order #%s saved, but processing is delayed." % order_id,
            "error"
        )

    return redirect(url_for("orders"))


@app.route("/orders")
def orders():
    try:
        rows = query(
            "SELECT o.order_id, c.full_name, p.name AS product, "
            "o.quantity, o.total_amount, o.status, o.created_at "
            "FROM orders o "
            "JOIN customers c ON c.customer_id = o.customer_id "
            "JOIN products p ON p.product_id = o.product_id "
            "ORDER BY o.order_id DESC LIMIT 10"
        )

    except Exception:
        log.exception("ERROR: could not read orders from RDS")
        return "Database error. Check application log.", 500

    return render_template("orders.html", orders=rows)


@app.route("/upload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        file = request.files.get("image")
        ext = os.path.splitext(file.filename)[1].lower() if file else ""

        if not file or not file.filename or ext not in (
            ".jpg", ".jpeg", ".png", ".svg", ".webp"
        ):
            flash(
                "Please choose a JPG, PNG, WEBP or SVG image.",
                "error"
            )
            return redirect(url_for("upload"))

        try:
            product_id = int(request.form.get("product_id", ""))
        except ValueError:
            flash("Invalid product selection.", "error")
            return redirect(url_for("upload"))

        if not S3_BUCKET:
            flash("S3 bucket is not configured.", "error")
            return redirect(url_for("upload"))

        key = "products/%s%s" % (uuid.uuid4().hex, ext)

        content_type = (
            mimetypes.guess_type(file.filename)[0]
            or "application/octet-stream"
        )

        try:
            s3.upload_fileobj(
                file,
                S3_BUCKET,
                key,
                ExtraArgs={"ContentType": content_type}
            )

            db = get_db()

            try:
                with db.cursor() as cur:
                    cur.execute(
                        "UPDATE products SET image_key=%s "
                        "WHERE product_id=%s",
                        (key, product_id)
                    )

                    if cur.rowcount == 0:
                        raise ValueError("Product not found")

                db.commit()

            except Exception:
                db.rollback()
                raise

            finally:
                db.close()

            log.info("Uploaded %s to S3 bucket %s", key, S3_BUCKET)
            flash("Image uploaded: " + key, "ok")

        except Exception:
            log.exception("ERROR: image upload to S3 failed")
            flash("Upload failed. Check the application log.", "error")

        return redirect(url_for("upload"))

    products = query(
        "SELECT product_id, name FROM products ORDER BY product_id"
    )

    return render_template("upload.html", products=products)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
