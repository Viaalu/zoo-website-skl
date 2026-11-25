import sqlite3

from flask import Flask, render_template, request, redirect, url_for, flash, session
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "dev-secret-key-change-me"

DB_NAME = "users.db"
TICKET_TYPES = (
    ("adult", "Adult", "Ages 16–64"),
    ("child", "Child", "Ages 3–15"),
    ("senior", "Senior", "Ages 65 and over"),
    ("family_pass", "Family pass", "2 adults and 2 children"),
)


def init_db():
    conn = sqlite3.connect(DB_NAME)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT,
            password TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ticket_selections (
            user_id INTEGER PRIMARY KEY,
            adult INTEGER NOT NULL DEFAULT 0 CHECK (adult >= 0),
            child INTEGER NOT NULL DEFAULT 0 CHECK (child >= 0),
            senior INTEGER NOT NULL DEFAULT 0 CHECK (senior >= 0),
            family_pass INTEGER NOT NULL DEFAULT 0 CHECK (family_pass >= 0),
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id)
        )
        """
    )
    conn.commit()
    conn.close()


@app.route("/")
def home():
    return render_template("index.html", title="Home")


@app.route("/about")
def about():
    return render_template("about.html", title="About")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = sqlite3.connect(DB_NAME)

        existing_user = conn.execute(
            "SELECT 1 FROM users WHERE username = ?",
            (username,)
        ).fetchone()

        if existing_user:
            conn.close()
            flash("That username already exists.", "error")
            return render_template("register.html", title="Register")

        conn.execute(
            "INSERT INTO users (username, password) VALUES (?, ?)",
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

        conn = sqlite3.connect(DB_NAME)
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()
        conn.close()

        if user and check_password_hash(user[2], password):
            session["user"] = username
            flash("Logged in successfully.", "success")
            return redirect(url_for("home"))

        flash("Invalid username or password.", "error")
        
    return render_template("login.html", title="Log in")


@app.route("/logout")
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

    conn = sqlite3.connect(DB_NAME)
    try:
        user = conn.execute(
            "SELECT id FROM users WHERE username = ?",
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
                VALUES (?, ?, ?, ?, ?)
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
            flash("Your ticket selection has been saved.", "success")
            return redirect(url_for("tickets"))

        saved_selection = conn.execute(
            """
            SELECT adult, child, senior, family_pass
            FROM ticket_selections
            WHERE user_id = ?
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


@app.errorhandler(404)
def not_found(e):
    return render_template("404.html", title="Not found"), 404


if __name__ == "__main__":
    init_db()
    app.run(debug=True)