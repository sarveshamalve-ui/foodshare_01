
from flask import Flask, render_template, request, redirect, url_for, session, flash
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps

app = Flask(__name__)
app.secret_key = "foodshare-development-secret-key"

DATABASE = "database.db"


def get_db():
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def create_tables():
    db = get_db()

    db.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL,
            verified INTEGER DEFAULT 0
        )
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS food (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            donor_id INTEGER NOT NULL,
            food_name TEXT NOT NULL,
            quantity TEXT NOT NULL,
            location TEXT NOT NULL,
            prepared_time TEXT NOT NULL,
            collection_deadline TEXT NOT NULL,
            description TEXT,
            status TEXT DEFAULT 'Available',
            FOREIGN KEY (donor_id) REFERENCES users(id)
        )
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS food_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            food_id INTEGER NOT NULL,
            recipient_id INTEGER NOT NULL,
            status TEXT DEFAULT 'Pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (food_id) REFERENCES food(id),
            FOREIGN KEY (recipient_id) REFERENCES users(id),
            UNIQUE(food_id, recipient_id)
        )
    """)

    db.commit()
    db.close()


def login_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return function(*args, **kwargs)
    return wrapper


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "")

        if not name or not email or not password:
            flash("Please fill in all required fields.", "error")
            return redirect(url_for("register"))

        if len(password) < 8:
            flash("Password must contain at least 8 characters.", "error")
            return redirect(url_for("register"))

        if role not in ["donor", "recipient"]:
            flash("Please select a valid account type.", "error")
            return redirect(url_for("register"))

        db = get_db()

        try:
            db.execute("""
                INSERT INTO users (name, email, password, role, verified)
                VALUES (?, ?, ?, ?, ?)
            """, (
                name,
                email,
                generate_password_hash(password),
                role,
                1 if role == "donor" else 0
            ))

            db.commit()
            flash("Registration successful! Please log in.", "success")
            return redirect(url_for("login"))

        except sqlite3.IntegrityError:
            flash("This email is already registered.", "error")

        finally:
            db.close()

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE email = ?", (email,)
        ).fetchone()
        db.close()

        if user and check_password_hash(user["password"], password):
            session["user_id"] = user["id"]
            session["name"] = user["name"]
            session["role"] = user["role"]
            session["verified"] = user["verified"]

            return redirect(url_for("dashboard"))

        flash("Invalid email or password.", "error")

    return render_template("login.html")


@app.route("/dashboard")
@login_required
def dashboard():
    return render_template(
        "dashboard.html",
        name=session["name"],
        role=session["role"],
        verified=session.get("verified", 0)
    )


@app.route("/add-food", methods=["GET", "POST"])
@login_required
def add_food():
    if session["role"] != "donor":
        flash("Only donors can add food donations.", "error")
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        food_name = request.form.get("food_name", "").strip()
        quantity = request.form.get("quantity", "").strip()
        location = request.form.get("location", "").strip()
        prepared_time = request.form.get("prepared_time", "").strip()
        collection_deadline = request.form.get("collection_deadline", "").strip()
        description = request.form.get("description", "").strip()

        if not all([
            food_name, quantity, location,
            prepared_time, collection_deadline
        ]):
            flash("Please complete all required fields.", "error")
            return redirect(url_for("add_food"))

        db = get_db()
        db.execute("""
            INSERT INTO food (
                donor_id, food_name, quantity, location,
                prepared_time, collection_deadline, description
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            session["user_id"], food_name, quantity, location,
            prepared_time, collection_deadline, description
        ))

        db.commit()
        db.close()

        flash("Food donation added successfully!", "success")
        return redirect(url_for("food_listings"))

    return render_template("add_food.html")


@app.route("/food")
@login_required
def food_listings():
    db = get_db()

    foods = db.execute("""
        SELECT food.*, users.name AS donor_name
        FROM food
        JOIN users ON food.donor_id = users.id
        WHERE food.status = 'Available'
        ORDER BY food.id DESC
    """).fetchall()

    db.close()

    return render_template("food_listings.html", foods=foods)


@app.route("/request-food/<int:food_id>", methods=["POST"])
@login_required
def request_food(food_id):
    if session["role"] != "recipient":
        flash("Only recipients can request food.", "error")
        return redirect(url_for("food_listings"))

    db = get_db()

    food = db.execute(
        "SELECT * FROM food WHERE id = ? AND status = 'Available'",
        (food_id,)
    ).fetchone()

    if not food:
        db.close()
        flash("This food donation is no longer available.", "error")
        return redirect(url_for("food_listings"))

    if food["donor_id"] == session["user_id"]:
        db.close()
        flash("You cannot request your own donation.", "error")
        return redirect(url_for("food_listings"))

    try:
        db.execute("""
            INSERT INTO food_requests (food_id, recipient_id)
            VALUES (?, ?)
        """, (food_id, session["user_id"]))

        db.commit()
        flash("Your food request has been sent to the donor!", "success")

    except sqlite3.IntegrityError:
        flash("You have already requested this donation.", "error")

    finally:
        db.close()

    return redirect(url_for("my_requests"))


@app.route("/my-requests")
@login_required
def my_requests():
    if session["role"] != "recipient":
        flash("This page is for recipients only.", "error")
        return redirect(url_for("dashboard"))

    db = get_db()

    requests_list = db.execute("""
        SELECT food_requests.*, food.food_name, food.quantity,
               food.location, users.name AS donor_name
        FROM food_requests
        JOIN food ON food_requests.food_id = food.id
        JOIN users ON food.donor_id = users.id
        WHERE food_requests.recipient_id = ?
        ORDER BY food_requests.id DESC
    """, (session["user_id"],)).fetchall()

    db.close()

    return render_template(
        "my_requests.html",
        requests_list=requests_list
    )


@app.route("/donation-requests")
@login_required
def donation_requests():
    if session["role"] != "donor":
        flash("This page is for donors only.", "error")
        return redirect(url_for("dashboard"))

    db = get_db()

    incoming_requests = db.execute("""
        SELECT food_requests.*, food.food_name, food.quantity,
               food.location, users.name AS recipient_name,
               users.email AS recipient_email
        FROM food_requests
        JOIN food ON food_requests.food_id = food.id
        JOIN users ON food_requests.recipient_id = users.id
        WHERE food.donor_id = ?
        ORDER BY food_requests.id DESC
    """, (session["user_id"],)).fetchall()

    db.close()

    return render_template(
        "donation_requests.html",
        incoming_requests=incoming_requests
    )


@app.route("/update-request/<int:request_id>/<action>", methods=["POST"])
@login_required
def update_request(request_id, action):
    if session["role"] != "donor":
        flash("Only donors can manage requests.", "error")
        return redirect(url_for("dashboard"))

    if action not in ["accept", "reject"]:
        flash("Invalid request action.", "error")
        return redirect(url_for("donation_requests"))

    db = get_db()

    food_request = db.execute("""
        SELECT food_requests.id, food_requests.status, food.id AS food_id
        FROM food_requests
        JOIN food ON food_requests.food_id = food.id
        WHERE food_requests.id = ? AND food.donor_id = ?
    """, (request_id, session["user_id"])).fetchone()

    if not food_request or food_request["status"] != "Pending":
        db.close()
        flash("This request cannot be updated.", "error")
        return redirect(url_for("donation_requests"))

    if action == "accept":
        # Accept only if the donation is still available.
        cursor = db.execute("""
            UPDATE food
            SET status = 'Reserved'
            WHERE id = ? AND status = 'Available'
        """, (food_request["food_id"],))

        if cursor.rowcount == 0:
            db.close()
            flash("This donation is no longer available.", "error")
            return redirect(url_for("donation_requests"))

        db.execute("""
            UPDATE food_requests
            SET status = 'Accepted'
            WHERE id = ?
        """, (request_id,))

        # Other pending requests for this food are declined.
        db.execute("""
            UPDATE food_requests
            SET status = 'Rejected'
            WHERE food_id = ? AND id != ? AND status = 'Pending'
        """, (food_request["food_id"], request_id))

        flash("Food request accepted successfully!", "success")

    else:
        db.execute("""
            UPDATE food_requests
            SET status = 'Rejected'
            WHERE id = ?
        """, (request_id,))

        flash("Food request rejected.", "success")

    db.commit()
    db.close()

    return redirect(url_for("donation_requests"))


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("home"))


if __name__ == "__main__":
    create_tables()
    app.run(debug=True)
