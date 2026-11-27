import os
import re
import psycopg
import smtplib
import ssl
import json

from pathlib import Path
from email.message import EmailMessage

from flask import Flask, render_template, request, redirect, url_for, flash, session
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY")

ANIMALS_FILE = Path(__file__).parent / "data" / "animals.json"

with ANIMALS_FILE.open(encoding="utf-8") as file:
    ANIMALS = json.load(file)

TICKET_TYPES = (
    ("adult", "Adult", "Ages 16–64", 15),
    ("child", "Child", "Ages 3–15", 10),
    ("senior", "Senior", "Ages 65 and over", 10),
    ("family_pass", "Family pass", "2 adults and 2 children", 40),
)



def get_db():
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not configured.")
    return psycopg.connect(database_url, sslmode="require")


@app.route("/")
def home():
    return render_template("index.html", title="Home", animals=ANIMALS)


@app.route("/animals/<animal>")
def animal_detail(animal):
    selected_animal = ANIMALS.get(animal)
    if selected_animal is None:
        return not_found(None)

    return render_template(
        "animal.html",
        title=selected_animal["name"],
        animal=selected_animal,
    )


@app.route("/about")
def about():
    return render_template("about.html", title="About")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()

        existing_user = conn.execute(
            "SELECT 1 FROM users WHERE username = %s",
            (username,)
        ).fetchone()

        if existing_user:
            conn.close()
            flash("That username already exists.", "error")
            return render_template("register.html", title="Register")

        conn.execute(
            "INSERT INTO users (username, password) VALUES (%s, %s)",
            (username, generate_password_hash(password))
        )
        conn.commit()
        conn.close()

        flash("Account created successfully!", "success")
        return redirect(url_for("login"))

    return render_template("register.html", title="Register")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = %s",
            (username,)
        ).fetchone()
        conn.close()

        if user and check_password_hash(user[2], password):
            session["user"] = username
            flash("Logged in successfully.", "success")
            return redirect(url_for("home"))

        flash("Invalid username or password.", "error")
        
    return render_template("login.html", title="Log in")


@app.route("/logout", methods=["POST"])
def logout():
    session.pop("user", None)
    flash("Logged out.", "success")
    return redirect(url_for("home"))


@app.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        message = request.form.get("message", "").strip()

        if not name or not message:
            flash("Please fill in both fields.", "error")
        else:
            flash("Message sent.", "success")
            return redirect(url_for("contact"))

    return render_template("contact.html", title="Contact")

@app.route("/tickets", methods=["GET","POST"])
def tickets():
    username = session.get("user")
    if not username:
        flash("Please log in to view and save your ticket selection.", "error")
        return redirect(url_for("login"))

    ticket_fields = tuple(ticket[0] for ticket in TICKET_TYPES)
    quantities = {field: 0 for field in ticket_fields}

    if request.method == "POST":
        try:
            for field in ticket_fields:
                raw_quantity = request.form.get(field, "").strip()
                if not raw_quantity.isascii() or not raw_quantity.isdigit():
                    raise ValueError

                quantity = int(raw_quantity)
                if quantity > 9223372036854775807:
                    raise ValueError
                quantities[field] = quantity
        except ValueError:
            flash("Enter a whole number of 0 or more for each ticket.", "error")
            return render_template(
                "tickets.html",
                title="Tickets",
                quantities=quantities,
                ticket_types=TICKET_TYPES,
            ), 400

    conn = get_db()
    try:
        user = conn.execute(
            "SELECT id FROM users WHERE username = %s",
            (username,)
        ).fetchone()

        if not user:
            session.pop("user", None)
            flash("Your account could not be found. Please log in again.", "error")
            return redirect(url_for("login"))

        user_id = user[0]
        if request.method == "POST":
            conn.execute(
                """
                INSERT INTO ticket_selections
                    (user_id, adult, child, senior, family_pass)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT(user_id) DO UPDATE SET
                    adult = excluded.adult,
                    child = excluded.child,
                    senior = excluded.senior,
                    family_pass = excluded.family_pass,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (
                    user_id,
                    quantities["adult"],
                    quantities["child"],
                    quantities["senior"],
                    quantities["family_pass"],
                )
            )
            conn.commit()
            return redirect(url_for("booking"))

        saved_selection = conn.execute(
            """
            SELECT adult, child, senior, family_pass
            FROM ticket_selections
            WHERE user_id = %s
            """,
            (user_id,)
        ).fetchone()
        if saved_selection:
            quantities = dict(zip(ticket_fields, saved_selection))
    finally:
        conn.close()

    return render_template(
        "tickets.html",
        title="Tickets",
        quantities=quantities,
        ticket_types=TICKET_TYPES,
    )


@app.route("/booking", methods=["GET", "POST"])
def booking():
    username = session.get("user")
    if not username:
        flash("Please log in to view your booking.", "error")
        return redirect(url_for("login"))

    ticket_fields = tuple(ticket[0] for ticket in TICKET_TYPES)
    conn = get_db()
    try:
        user = conn.execute(
            "SELECT id FROM users WHERE username = %s",
            (username,)
        ).fetchone()

        if not user:
            session.pop("user", None)
            flash("Your account could not be found. Please log in again.", "error")
            return redirect(url_for("login"))

        saved_selection = conn.execute(
            """
            SELECT adult, child, senior, family_pass
            FROM ticket_selections
            WHERE user_id = %s
            """,
            (user[0],)
        ).fetchone()
    finally:
        conn.close()

    if not saved_selection:
        flash("Choose your tickets before continuing to booking.", "error")
        return redirect(url_for("tickets"))

    quantities = dict(zip(ticket_fields, saved_selection))
    email_address = ""
    if request.method == "POST":
        email_address = request.form.get("email", "").strip()
        if (
            len(email_address) > 254
            or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email_address)
        ):
            flash("Enter a valid email address.", "error")
        else:
            smtp_host = os.environ.get("SMTP_HOST")
            smtp_username = os.environ.get("SMTP_USERNAME")
            smtp_password = os.environ.get("SMTP_PASSWORD")
            from_address = os.environ.get("SMTP_FROM", smtp_username or "")
            try:
                smtp_port = int(os.environ.get("SMTP_PORT", "587"))
            except ValueError:
                smtp_port = 0

            if not all((smtp_host, smtp_username, smtp_password, from_address)) or not 1 <= smtp_port <= 65535:
                flash("Email sending is not configured. Set the SMTP environment variables and try again.", "error")
            else:
                total = sum(quantities.values())
                lines = [
                    f"{label}: {quantities[key]} x £{price} each"
                    for key, label, _, price in TICKET_TYPES
                ]
                message = EmailMessage()
                message["Subject"] = "Your Rigit Zoo booking confirmation"
                message["From"] = from_address
                message["To"] = email_address
                message.set_content(
                    "Thank you for booking with Rigit Zoo!\n\n"
                    + "\n".join(lines)
                    + f"\n\nTotal tickets: {total}\n"
                )

                try:
                    with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
                        server.ehlo()
                        server.starttls(context=ssl.create_default_context())
                        server.ehlo()
                        server.login(smtp_username, smtp_password)
                        server.send_message(message)
                except (OSError, smtplib.SMTPException):
                    app.logger.exception("Failed to send booking confirmation")
                    flash("The confirmation email could not be sent. Check the email settings and try again.", "error")
                else:
                    flash("Your booking confirmation was emailed.", "success")
                    return redirect(url_for("booking"))

    return render_template(
        "booking.html",
        title="Booking",
        quantities=quantities,
        ticket_types=TICKET_TYPES,
        email_address=email_address,
    )


@app.errorhandler(404)
def not_found(e):
    return render_template("404.html", title="Not found"), 404


if __name__ == "__main__":
    app.run(debug=True)