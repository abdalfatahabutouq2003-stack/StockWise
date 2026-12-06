import csv
import io
import os
import sqlite3
from datetime import date, datetime, timedelta
from functools import wraps
from math import sqrt

from flask import Flask, flash, g, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.environ.get("DATABASE_URL", os.path.join(BASE_DIR, "stockwise.db"))
SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-this-secret")

app = Flask(__name__)
app.secret_key = SECRET_KEY


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return get_db().execute(
        "SELECT u.*, b.name AS business_name, b.currency FROM users u "
        "JOIN businesses b ON b.id=u.business_id WHERE u.id=?", (user_id,)
    ).fetchone()


def init_db(seed=True):
    db = get_db()
    db.executescript("""
    CREATE TABLE IF NOT EXISTS businesses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        business_type TEXT NOT NULL DEFAULT 'Retail',
        currency TEXT NOT NULL DEFAULT 'JOD',
        reorder_default REAL NOT NULL DEFAULT 10,
        notification_preferences TEXT NOT NULL DEFAULT 'low_stock,expiration'
    );
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        email TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'owner',
        FOREIGN KEY(business_id) REFERENCES businesses(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS categories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        UNIQUE(business_id, name),
        FOREIGN KEY(business_id) REFERENCES businesses(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS suppliers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        contact_person TEXT,
        phone TEXT,
        email TEXT,
        address TEXT,
        notes TEXT,
        UNIQUE(business_id, name),
        FOREIGN KEY(business_id) REFERENCES businesses(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL,
        sku TEXT NOT NULL,
        name TEXT NOT NULL,
        category_id INTEGER,
        supplier_id INTEGER,
        description TEXT,
        quantity REAL NOT NULL DEFAULT 0 CHECK(quantity >= 0),
        reorder_level REAL NOT NULL DEFAULT 0,
        safety_stock REAL NOT NULL DEFAULT 0,
        lead_time_days INTEGER NOT NULL DEFAULT 7,
        average_daily_demand REAL NOT NULL DEFAULT 0,
        unit_cost REAL NOT NULL DEFAULT 0,
        selling_price REAL NOT NULL DEFAULT 0,
        ordering_cost REAL NOT NULL DEFAULT 0,
        annual_holding_cost REAL NOT NULL DEFAULT 0,
        annual_demand REAL NOT NULL DEFAULT 0,
        expiration_date TEXT,
        created_at TEXT NOT NULL,
        UNIQUE(business_id, sku),
        FOREIGN KEY(business_id) REFERENCES businesses(id) ON DELETE CASCADE,
        FOREIGN KEY(category_id) REFERENCES categories(id) ON DELETE SET NULL,
        FOREIGN KEY(supplier_id) REFERENCES suppliers(id) ON DELETE SET NULL
    );
    CREATE TABLE IF NOT EXISTS inventory_transactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL,
        product_id INTEGER NOT NULL,
        movement_type TEXT NOT NULL,
        quantity REAL NOT NULL,
        previous_stock REAL NOT NULL,
        new_stock REAL NOT NULL,
        transaction_date TEXT NOT NULL,
        reference_number TEXT,
        unit_cost REAL,
        selling_price REAL,
        customer TEXT,
        notes TEXT,
        FOREIGN KEY(business_id) REFERENCES businesses(id) ON DELETE CASCADE,
        FOREIGN KEY(product_id) REFERENCES products(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_products_business ON products(business_id);
    CREATE INDEX IF NOT EXISTS idx_transactions_business ON inventory_transactions(business_id);
    CREATE INDEX IF NOT EXISTS idx_transactions_product ON inventory_transactions(product_id);
    """)
    db.commit()
    if seed and db.execute("SELECT COUNT(*) FROM businesses").fetchone()[0] == 0:
        seed_database(db)


def seed_database(db):
    cur = db.execute("INSERT INTO businesses(name, business_type, currency) VALUES (?, ?, ?)",
                      ("Amman Grocery Demo", "Grocery / Retail", "JOD"))
    business_id = cur.lastrowid
    db.execute("INSERT INTO users(business_id,name,email,password_hash,role) VALUES (?,?,?,?,?)",
               (business_id, "Demo Administrator", "demo@stockwise.local",
                generate_password_hash("StockWise123!"), "owner"))

    categories = ["Food & Pantry", "Beverages", "Personal Care", "Household", "Snacks"]
    category_ids = {}
    for name in categories:
        cur = db.execute("INSERT INTO categories(business_id,name) VALUES (?,?)", (business_id, name))
        category_ids[name] = cur.lastrowid

    suppliers = [
        ("Jordan Fresh Supply", "M. Haddad", "+962 6 555 0101", "orders@jfs.jo", "Amman"),
        ("Levant Wholesale", "Sara Khalil", "+962 79 555 0102", "sales@levant.jo", "Zarqa"),
        ("Green Valley Co.", "Omar Saleh", "+962 78 555 0103", "info@greenvalley.jo", "Irbid"),
    ]
    supplier_ids = {}
    for name, contact, phone, email, address in suppliers:
        cur = db.execute(
            "INSERT INTO suppliers(business_id,name,contact_person,phone,email,address) VALUES (?,?,?,?,?,?)",
            (business_id, name, contact, phone, email, address))
        supplier_ids[name] = cur.lastrowid

    samples = [
        ("PAN-001","Premium Olive Oil 1L","Food & Pantry","Jordan Fresh Supply",18,6,5,14,0.95,1.80,5.0,0.30,420,35),
        ("PAN-002","Basmati Rice 2kg","Food & Pantry","Levant Wholesale",42,12,8,8,1.65,2.75,4.5,0.45,620,120),
        ("PAN-003","Tomato Paste 400g","Food & Pantry","Jordan Fresh Supply",8,10,4,7,0.35,0.70,3.0,0.12,300,75),
        ("BEV-001","Mineral Water 1.5L","Beverages","Green Valley Co.",96,24,15,3,0.20,0.35,2.0,0.08,1800,20),
        ("BEV-002","Fresh Orange Juice 1L","Beverages","Green Valley Co.",7,12,6,4,0.72,1.25,3.0,0.25,350,5),
        ("BEV-003","Arabic Coffee 250g","Beverages","Jordan Fresh Supply",14,5,3,10,2.10,3.50,7.0,0.55,180,25),
        ("PER-001","Shampoo 400ml","Personal Care","Levant Wholesale",22,8,5,9,1.20,2.20,5.0,0.35,260,0),
        ("PER-002","Toothpaste 100ml","Personal Care","Levant Wholesale",5,8,4,7,0.55,1.10,4.0,0.18,240,0),
        ("PER-003","Liquid Hand Soap 500ml","Personal Care","Green Valley Co.",31,10,6,5,0.75,1.45,4.0,0.20,420,0),
        ("HOU-001","Laundry Detergent 3kg","Household","Levant Wholesale",11,6,4,12,3.10,5.25,8.0,0.70,140,0),
        ("HOU-002","Dishwashing Liquid 750ml","Household","Green Valley Co.",26,9,5,6,0.80,1.55,4.0,0.22,380,0),
        ("HOU-003","Trash Bags 30pcs","Household","Levant Wholesale",3,9,5,8,1.15,2.10,5.0,0.30,210,0),
        ("SNK-001","Chocolate Bar 70g","Snacks","Jordan Fresh Supply",48,15,8,5,0.28,0.55,3.0,0.10,900,55),
        ("SNK-002","Salted Chips 150g","Snacks","Green Valley Co.",9,14,7,4,0.45,0.85,3.5,0.15,680,60),
        ("SNK-003","Dates 500g","Snacks","Jordan Fresh Supply",20,7,4,11,1.80,3.15,6.0,0.55,160,18),
        ("PAN-004","Feta Cheese 500g","Food & Pantry","Levant Wholesale",4,8,5,3,1.45,2.35,4.0,0.40,280,12),
        ("PAN-005","Canned Tuna 160g","Food & Pantry","Jordan Fresh Supply",34,12,6,9,0.62,1.25,4.5,0.20,500,50),
        ("BEV-004","Iced Tea 500ml","Beverages","Green Valley Co.",15,10,5,4,0.38,0.75,3.0,0.12,550,15),
        ("PER-004","Shaving Cream 200ml","Personal Care","Levant Wholesale",0,7,4,10,1.10,2.00,5.0,0.30,120,0),
        ("HOU-004","Paper Towels 2 Rolls","Household","Green Valley Co.",19,8,5,6,0.85,1.65,4.0,0.24,330,0),
        ("SNK-004","Mixed Nuts 300g","Snacks","Jordan Fresh Supply",12,6,3,10,2.30,4.10,7.0,0.70,110,25),
        ("PAN-006","Lentils 1kg","Food & Pantry","Levant Wholesale",28,10,6,12,0.70,1.25,5.0,0.20,390,0),
        ("BEV-005","Sparkling Water 330ml","Beverages","Green Valley Co.",40,15,8,4,0.22,0.45,3.0,0.09,700,30),
        ("HOU-005","Floor Cleaner 1L","Household","Levant Wholesale",6,8,4,7,1.25,2.20,5.0,0.32,220,0),
    ]
    today = date.today()
    for (sku,name,cat,sup,qty,rop,safety,lead,cost,price,ordering,holding,annual_demand,expiry_days) in samples:
        exp = (today + timedelta(days=expiry_days)).isoformat() if expiry_days else None
        db.execute(
            "INSERT INTO products(business_id,sku,name,category_id,supplier_id,description,quantity,"
            "reorder_level,safety_stock,lead_time_days,average_daily_demand,unit_cost,selling_price,"
            "ordering_cost,annual_holding_cost,annual_demand,expiration_date,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (business_id,sku,name,category_ids[cat],supplier_ids[sup],
             f"Demonstration {name.lower()} product.",qty,rop,safety,lead,round(annual_demand/365,3),
             cost,price,ordering,holding,annual_demand,exp,today.isoformat()))

    products = db.execute("SELECT id, quantity, unit_cost, selling_price FROM products WHERE business_id=?", (business_id,)).fetchall()
    for p in products:
        if p["quantity"] > 0:
            db.execute(
                "INSERT INTO inventory_transactions(business_id,product_id,movement_type,quantity,"
                "previous_stock,new_stock,transaction_date,reference_number,unit_cost,notes)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (business_id,p["id"],"Purchase",p["quantity"],0,p["quantity"],
                 (today-timedelta(days=45)).isoformat(),"DEMO-OPEN",p["unit_cost"],"Opening inventory"))
        if p["quantity"] < 15:
            continue
        sale_qty = min(max(1, int(p["quantity"] * 0.12)), 8)
        db.execute(
            "INSERT INTO inventory_transactions(business_id,product_id,movement_type,quantity,"
            "previous_stock,new_stock,transaction_date,reference_number,selling_price,customer,notes)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (business_id,p["id"],"Sale",sale_qty,p["quantity"],p["quantity"]-sale_qty,
             (today-timedelta(days=3)).isoformat(),"DEMO-SALE",p["selling_price"],"Walk-in customer","Demonstration sale"))
        db.execute("UPDATE products SET quantity=? WHERE id=?", (p["quantity"]-sale_qty,p["id"]))
    db.commit()


@app.before_request
def ensure_database():
    init_db()


@app.context_processor
def inject_common():
    user = current_user()
    return {"current_user": user}


@app.route("/")
@login_required
def dashboard():
    db = get_db()
    bid = session["business_id"]
    products = db.execute(
        "SELECT p.*, c.name AS category_name FROM products p "
        "LEFT JOIN categories c ON c.id=p.category_id WHERE p.business_id=?",
        (bid,)
    ).fetchall()
    today = date.today()
    expiring_7 = sum(1 for p in products if p["expiration_date"] and 0 <= (date.fromisoformat(p["expiration_date"])-today).days <= 7)
    expired = sum(1 for p in products if p["expiration_date"] and date.fromisoformat(p["expiration_date"]) < today)
    low_stock = sum(1 for p in products if p["quantity"] <= p["reorder_level"])
    out_stock = sum(1 for p in products if p["quantity"] <= 0)
    transactions = db.execute(
        "SELECT t.*, p.name AS product_name FROM inventory_transactions t "
        "JOIN products p ON p.id=t.product_id WHERE t.business_id=? "
        "ORDER BY t.transaction_date DESC, t.id DESC LIMIT 8",
        (bid,)
    ).fetchall()
    categories = db.execute(
        "SELECT c.name, SUM(p.quantity*p.unit_cost) AS value FROM categories c "
        "JOIN products p ON p.category_id=c.id WHERE c.business_id=? GROUP BY c.id,c.name",
        (bid,)
    ).fetchall()
    top = db.execute(
        "SELECT p.name, SUM(CASE WHEN t.movement_type='Sale' THEN t.quantity ELSE 0 END) AS sold "
        "FROM products p LEFT JOIN inventory_transactions t ON t.product_id=p.id "
        "WHERE p.business_id=? GROUP BY p.id,p.name ORDER BY sold DESC LIMIT 5",
        (bid,)
    ).fetchall()
    return render_template("dashboard.html",
        total_products=len(products),
        total_units=sum(p["quantity"] for p in products),
        inventory_value=sum(p["quantity"]*p["unit_cost"] for p in products),
        low_stock=low_stock,
        out_stock=out_stock,
        expiring_7=expiring_7,
        expired=expired,
        transactions=transactions,
        low_items=[p for p in products if p["quantity"] <= p["reorder_level"]][:6],
        categories=categories,
        top=top)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = get_db().execute("SELECT * FROM users WHERE lower(email)=?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["business_id"] = user["business_id"]
            flash("Welcome back.", "success")
            return redirect(request.args.get("next") or url_for("dashboard"))
        flash("Invalid email or password.", "error")
    return render_template("login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        business = request.form.get("business", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if len(name) < 2 or len(business) < 2 or len(password) < 8:
            flash("Complete all fields; password must be at least 8 characters.", "error")
        else:
            db = get_db()
            if db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone():
                flash("An account with this email already exists.", "error")
            else:
                cur = db.execute("INSERT INTO businesses(name) VALUES (?)", (business,))
                bid = cur.lastrowid
                cur = db.execute(
                    "INSERT INTO users(business_id,name,email,password_hash) VALUES (?,?,?,?)",
                    (bid, name, email, generate_password_hash(password)))
                db.commit()
                session.clear()
                session["user_id"] = cur.lastrowid
                session["business_id"] = bid
                flash("Account created successfully.", "success")
                return redirect(url_for("dashboard"))
    return render_template("register.html")


@app.route("/logout")
@login_required
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


@app.route("/products")
@login_required
def products():
    db = get_db()
    bid = session["business_id"]
    search = request.args.get("search", "").strip()
    category = request.args.get("category", "")
    sort = request.args.get("sort", "name")
    where = "p.business_id=?"
    params = [bid]
    if search:
        where += " AND (p.name LIKE ? OR p.sku LIKE ?)"
        params.extend([f"%{search}%", f"%{search}%"])
    if category:
        where += " AND p.category_id=?"
        params.append(category)
    sort_map = {"name":"p.name ASC","sku":"p.sku ASC","stock":"p.quantity DESC","value":"(p.quantity*p.unit_cost) DESC"}
    rows = db.execute(
        "SELECT p.*, c.name AS category_name, s.name AS supplier_name FROM products p "
        "LEFT JOIN categories c ON c.id=p.category_id LEFT JOIN suppliers s ON s.id=p.supplier_id "
        f"WHERE {where} ORDER BY {sort_map.get(sort, 'p.name ASC')}",
        params
    ).fetchall()
    categories = db.execute("SELECT * FROM categories WHERE business_id=? ORDER BY name", (bid,)).fetchall()
    return render_template("products.html", products=rows, categories=categories)


def positive_number(value, field, allow_zero=True):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a valid number.")
    if number < 0 or (not allow_zero and number <= 0):
        raise ValueError(f"{field} must be {'positive' if not allow_zero else 'zero or greater'}.")
    return number


@app.route("/products/new", methods=["GET", "POST"])
@login_required
def product_new():
    db = get_db()
    bid = session["business_id"]
    categories = db.execute("SELECT * FROM categories WHERE business_id=? ORDER BY name", (bid,)).fetchall()
    suppliers = db.execute("SELECT * FROM suppliers WHERE business_id=? ORDER BY name", (bid,)).fetchall()
    if request.method == "POST":
        try:
            sku = request.form.get("sku", "").strip().upper()
            name = request.form.get("name", "").strip()
            if not sku or not name:
                raise ValueError("SKU and product name are required.")
            if db.execute("SELECT id FROM products WHERE business_id=? AND sku=?", (bid,sku)).fetchone():
                raise ValueError("A product with this SKU already exists.")
            values = {
                "quantity": positive_number(request.form.get("quantity"), "Quantity"),
                "reorder_level": positive_number(request.form.get("reorder_level"), "Reorder level"),
                "safety_stock": positive_number(request.form.get("safety_stock"), "Safety stock"),
                "lead_time_days": int(positive_number(request.form.get("lead_time_days","7"), "Lead time", False)),
                "average_daily_demand": positive_number(request.form.get("average_daily_demand","0"), "Average daily demand"),
                "unit_cost": positive_number(request.form.get("unit_cost"), "Unit cost"),
                "selling_price": positive_number(request.form.get("selling_price"), "Selling price"),
                "ordering_cost": positive_number(request.form.get("ordering_cost","0"), "Ordering cost"),
                "annual_holding_cost": positive_number(request.form.get("annual_holding_cost","0"), "Annual holding cost"),
                "annual_demand": positive_number(request.form.get("annual_demand","0"), "Annual demand"),
            }
            exp = request.form.get("expiration_date") or None
            if exp:
                date.fromisoformat(exp)
            db.execute(
                "INSERT INTO products(business_id,sku,name,category_id,supplier_id,description,quantity,"
                "reorder_level,safety_stock,lead_time_days,average_daily_demand,unit_cost,selling_price,"
                "ordering_cost,annual_holding_cost,annual_demand,expiration_date,created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (bid,sku,name,request.form.get("category_id") or None,
                 request.form.get("supplier_id") or None,request.form.get("description","").strip(),
                 values["quantity"],values["reorder_level"],values["safety_stock"],values["lead_time_days"],
                 values["average_daily_demand"],values["unit_cost"],values["selling_price"],
                 values["ordering_cost"],values["annual_holding_cost"],values["annual_demand"],exp,date.today().isoformat()))
            db.commit()
            flash("Product created.", "success")
            return redirect(url_for("products"))
        except (ValueError, sqlite3.IntegrityError) as exc:
            flash(str(exc), "error")
    return render_template("product_form.html", product=None, categories=categories, suppliers=suppliers)


@app.route("/products/<int:product_id>/edit", methods=["GET","POST"])
@login_required
def product_edit(product_id):
    db = get_db()
    bid = session["business_id"]
    product = db.execute("SELECT * FROM products WHERE id=? AND business_id=?", (product_id,bid)).fetchone()
    if not product:
        flash("Product not found.", "error")
        return redirect(url_for("products"))
    categories = db.execute("SELECT * FROM categories WHERE business_id=? ORDER BY name", (bid,)).fetchall()
    suppliers = db.execute("SELECT * FROM suppliers WHERE business_id=? ORDER BY name", (bid,)).fetchall()
    if request.method == "POST":
        try:
            sku = request.form.get("sku","").strip().upper()
            name = request.form.get("name","").strip()
            if not sku or not name:
                raise ValueError("SKU and product name are required.")
            duplicate = db.execute("SELECT id FROM products WHERE business_id=? AND sku=? AND id<>?",
                                   (bid,sku,product_id)).fetchone()
            if duplicate:
                raise ValueError("A product with this SKU already exists.")
            numeric = {
                "quantity": positive_number(request.form.get("quantity"), "Quantity"),
                "reorder_level": positive_number(request.form.get("reorder_level"), "Reorder level"),
                "safety_stock": positive_number(request.form.get("safety_stock"), "Safety stock"),
                "lead_time_days": int(positive_number(request.form.get("lead_time_days","7"), "Lead time", False)),
                "average_daily_demand": positive_number(request.form.get("average_daily_demand","0"), "Average daily demand"),
                "unit_cost": positive_number(request.form.get("unit_cost"), "Unit cost"),
                "selling_price": positive_number(request.form.get("selling_price"), "Selling price"),
                "ordering_cost": positive_number(request.form.get("ordering_cost","0"), "Ordering cost"),
                "annual_holding_cost": positive_number(request.form.get("annual_holding_cost","0"), "Annual holding cost"),
                "annual_demand": positive_number(request.form.get("annual_demand","0"), "Annual demand"),
            }
            exp = request.form.get("expiration_date") or None
            if exp:
                date.fromisoformat(exp)
            db.execute(
                "UPDATE products SET sku=?,name=?,category_id=?,supplier_id=?,description=?,quantity=?,"
                "reorder_level=?,safety_stock=?,lead_time_days=?,average_daily_demand=?,unit_cost=?,"
                "selling_price=?,ordering_cost=?,annual_holding_cost=?,annual_demand=?,expiration_date=? "
                "WHERE id=? AND business_id=?",
                (sku,name,request.form.get("category_id") or None,request.form.get("supplier_id") or None,
                 request.form.get("description","").strip(),numeric["quantity"],numeric["reorder_level"],
                 numeric["safety_stock"],numeric["lead_time_days"],numeric["average_daily_demand"],
                 numeric["unit_cost"],numeric["selling_price"],numeric["ordering_cost"],
                 numeric["annual_holding_cost"],numeric["annual_demand"],exp,product_id,bid))
            db.commit()
            flash("Product updated.", "success")
            return redirect(url_for("products"))
        except (ValueError, sqlite3.IntegrityError) as exc:
            flash(str(exc), "error")
    return render_template("product_form.html", product=product, categories=categories, suppliers=suppliers)


@app.route("/products/<int:product_id>/delete", methods=["POST"])
@login_required
def product_delete(product_id):
    db = get_db()
    bid = session["business_id"]
    product = db.execute("SELECT id FROM products WHERE id=? AND business_id=?", (product_id,bid)).fetchone()
    if not product:
        flash("Product not found.", "error")
    else:
        db.execute("DELETE FROM products WHERE id=? AND business_id=?", (product_id,bid))
        db.commit()
        flash("Product deleted.", "success")
    return redirect(url_for("products"))


def add_movement(db, bid, product_id, movement_type, quantity, previous, new,
                 transaction_date, reference, notes="", unit_cost=None, selling_price=None, customer=None):
    db.execute(
        "INSERT INTO inventory_transactions(business_id,product_id,movement_type,quantity,"
        "previous_stock,new_stock,transaction_date,reference_number,unit_cost,selling_price,"
        "customer,notes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (bid,product_id,movement_type,quantity,previous,new,transaction_date,reference,
         unit_cost,selling_price,customer,notes))


@app.route("/transactions")
@login_required
def transactions():
    db = get_db()
    bid = session["business_id"]
    movement = request.args.get("movement", "")
    params = [bid]
    where = "t.business_id=?"
    if movement:
        where += " AND t.movement_type=?"
        params.append(movement)
    rows = db.execute(
        "SELECT t.*, p.name AS product_name, p.sku FROM inventory_transactions t "
        "JOIN products p ON p.id=t.product_id "
        f"WHERE {where} ORDER BY t.transaction_date DESC, t.id DESC LIMIT 500",
        params
    ).fetchall()
    return render_template("transactions.html", transactions=rows)


@app.route("/sales", methods=["GET","POST"])
@login_required
def sales():
    db = get_db()
    bid = session["business_id"]
    products = db.execute("SELECT * FROM products WHERE business_id=? ORDER BY name", (bid,)).fetchall()
    if request.method == "POST":
        try:
            pid = int(request.form["product_id"])
            quantity = positive_number(request.form["quantity"], "Quantity", False)
            price = positive_number(request.form["selling_price"], "Selling price")
            sale_date = request.form.get("sale_date") or date.today().isoformat()
            date.fromisoformat(sale_date)
            product = db.execute("SELECT * FROM products WHERE id=? AND business_id=?", (pid,bid)).fetchone()
            if not product:
                raise ValueError("Product not found.")
            if quantity > product["quantity"]:
                raise ValueError("Sale exceeds available stock.")
            db.execute("BEGIN")
            new_stock = product["quantity"] - quantity
            db.execute("UPDATE products SET quantity=? WHERE id=? AND business_id=?", (new_stock,pid,bid))
            add_movement(db,bid,pid,"Sale",quantity,product["quantity"],new_stock,sale_date,
                         request.form.get("reference_number","").strip(),
                         request.form.get("notes","").strip(),selling_price=price,
                         customer=request.form.get("customer","").strip())
            db.commit()
            flash("Sale recorded.", "success")
            return redirect(url_for("transactions"))
        except (KeyError, ValueError, sqlite3.IntegrityError) as exc:
            db.rollback()
            flash(str(exc), "error")
    rows = db.execute(
        "SELECT t.*, p.name AS product_name FROM inventory_transactions t "
        "JOIN products p ON p.id=t.product_id "
        "WHERE t.business_id=? AND t.movement_type='Sale' ORDER BY t.transaction_date DESC,t.id DESC LIMIT 100",
        (bid,)
    ).fetchall()
    return render_template("sales.html", products=products, sales=rows)


@app.route("/purchases", methods=["GET","POST"])
@login_required
def purchases():
    db = get_db()
    bid = session["business_id"]
    products = db.execute("SELECT * FROM products WHERE business_id=? ORDER BY name", (bid,)).fetchall()
    suppliers = db.execute("SELECT * FROM suppliers WHERE business_id=? ORDER BY name", (bid,)).fetchall()
    if request.method == "POST":
        try:
            pid = int(request.form["product_id"])
            quantity = positive_number(request.form["quantity"], "Quantity", False)
            unit_cost = positive_number(request.form["unit_cost"], "Unit cost")
            purchase_date = request.form.get("purchase_date") or date.today().isoformat()
            date.fromisoformat(purchase_date)
            product = db.execute("SELECT * FROM products WHERE id=? AND business_id=?", (pid,bid)).fetchone()
            if not product:
                raise ValueError("Product not found.")
            supplier = request.form.get("supplier_id")
            if supplier:
                if not db.execute("SELECT id FROM suppliers WHERE id=? AND business_id=?", (supplier,bid)).fetchone():
                    raise ValueError("Supplier not found.")
            db.execute("BEGIN")
            new_stock = product["quantity"] + quantity
            db.execute("UPDATE products SET quantity=?, unit_cost=? WHERE id=? AND business_id=?",
                       (new_stock,unit_cost,pid,bid))
            if supplier:
                db.execute("UPDATE products SET supplier_id=? WHERE id=? AND business_id=?", (supplier,pid,bid))
            add_movement(db,bid,pid,"Purchase",quantity,product["quantity"],new_stock,purchase_date,
                         request.form.get("reference_number","").strip(),
                         request.form.get("notes","").strip(),unit_cost=unit_cost)
            db.commit()
            flash("Purchase recorded.", "success")
            return redirect(url_for("transactions"))
        except (KeyError, ValueError, sqlite3.IntegrityError) as exc:
            db.rollback()
            flash(str(exc), "error")
    rows = db.execute(
        "SELECT t.*, p.name AS product_name FROM inventory_transactions t "
        "JOIN products p ON p.id=t.product_id "
        "WHERE t.business_id=? AND t.movement_type='Purchase' ORDER BY t.transaction_date DESC,t.id DESC LIMIT 100",
        (bid,)
    ).fetchall()
    return render_template("purchases.html", products=products, suppliers=suppliers, purchases=rows)


@app.route("/suppliers", methods=["GET","POST"])
@login_required
def suppliers():
    db = get_db()
    bid = session["business_id"]
    if request.method == "POST":
        name = request.form.get("name","").strip()
        if not name:
            flash("Supplier name is required.", "error")
        else:
            try:
                db.execute(
                    "INSERT INTO suppliers(business_id,name,contact_person,phone,email,address,notes)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (bid,name,request.form.get("contact_person","").strip(),request.form.get("phone","").strip(),
                     request.form.get("email","").strip(),request.form.get("address","").strip(),
                     request.form.get("notes","").strip()))
                db.commit()
                flash("Supplier added.", "success")
            except sqlite3.IntegrityError:
                db.rollback()
                flash("A supplier with this name already exists.", "error")
    rows = db.execute(
        "SELECT s.*, (SELECT COUNT(*) FROM products p WHERE p.supplier_id=s.id) AS product_count "
        "FROM suppliers s WHERE s.business_id=? ORDER BY s.name",
        (bid,)
    ).fetchall()
    return render_template("suppliers.html", suppliers=rows)


@app.route("/suppliers/<int:supplier_id>/delete", methods=["POST"])
@login_required
def supplier_delete(supplier_id):
    db = get_db()
    db.execute("DELETE FROM suppliers WHERE id=? AND business_id=?", (supplier_id,session["business_id"]))
    db.commit()
    flash("Supplier deleted.", "success")
    return redirect(url_for("suppliers"))


@app.route("/low-stock")
@login_required
def low_stock():
    db = get_db()
    bid = session["business_id"]
    rows = db.execute(
        "SELECT p.*, c.name AS category_name FROM products p "
        "LEFT JOIN categories c ON c.id=p.category_id "
        "WHERE p.business_id=? AND p.quantity<=p.reorder_level ORDER BY (p.quantity-p.reorder_level) ASC",
        (bid,)
    ).fetchall()
    return render_template("low_stock.html", products=rows)


@app.route("/expiration")
@login_required
def expiration():
    db = get_db()
    bid = session["business_id"]
    today = date.today()
    rows = db.execute(
        "SELECT p.*, c.name AS category_name FROM products p "
        "LEFT JOIN categories c ON c.id=p.category_id "
        "WHERE p.business_id=? AND p.expiration_date IS NOT NULL "
        "ORDER BY p.expiration_date",
        (bid,)
    ).fetchall()
    classified = []
    for p in rows:
        days = (date.fromisoformat(p["expiration_date"]) - today).days
        if days < 0:
            status = "Expired"
        elif days <= 7:
            status = "Expiring in 7 days"
        elif days <= 30:
            status = "Expiring in 30 days"
        else:
            status = "Safe"
        classified.append(dict(p, status=status, days_left=days))
    return render_template("expiration.html", products=classified)


@app.route("/analytics")
@login_required
def analytics():
    db = get_db()
    bid = session["business_id"]
    products = db.execute(
        "SELECT * FROM products WHERE business_id=? ORDER BY (annual_demand*unit_cost) DESC",
        (bid,)
    ).fetchall()
    total_value = sum(p["annual_demand"]*p["unit_cost"] for p in products)
    cumulative = 0
    abc = []
    for p in products:
        value = p["annual_demand"]*p["unit_cost"]
        cumulative += value
        pct = (cumulative/total_value*100) if total_value else 0
        classification = "A" if pct <= 80 else ("B" if pct <= 95 else "C")
        reorder = p["average_daily_demand"]*p["lead_time_days"]+p["safety_stock"]
        eoq = sqrt((2*max(p["annual_demand"],0)*max(p["ordering_cost"],0))/p["annual_holding_cost"]) if p["annual_holding_cost"]>0 else 0
        annual_orders = p["annual_demand"]/eoq if eoq > 0 else 0
        abc.append(dict(p, annual_value=value, classification=classification,
                        reorder_point=reorder, eoq=eoq,
                        estimated_ordering_cost=annual_orders*p["ordering_cost"] if eoq else 0,
                        estimated_holding_cost=(eoq/2*p["annual_holding_cost"]) if eoq else 0))
    dead_days = int(request.args.get("dead_days","90"))
    cutoff = (date.today()-timedelta(days=dead_days)).isoformat()
    dead = db.execute(
        "SELECT p.* FROM products p "
        "WHERE p.business_id=? AND NOT EXISTS "
        "(SELECT 1 FROM inventory_transactions t WHERE t.product_id=p.id AND t.movement_type='Sale' "
        "AND t.transaction_date>=?) ORDER BY p.quantity*p.unit_cost DESC",
        (bid,cutoff)
    ).fetchall()
    return render_template("analytics.html", abc=abc, dead=dead, dead_days=dead_days, total_value=total_value)


@app.route("/reports")
@login_required
def reports():
    db = get_db()
    bid = session["business_id"]
    report = request.args.get("type","inventory")
    category = request.args.get("category","")
    product_id = request.args.get("product","")
    start = request.args.get("start","")
    end = request.args.get("end","")

    params = [bid]
    where = "p.business_id=?"
    if category:
        where += " AND p.category_id=?"
        params.append(category)
    if product_id:
        where += " AND p.id=?"
        params.append(product_id)
    products = db.execute(
        "SELECT p.*, c.name AS category_name, s.name AS supplier_name FROM products p "
        "LEFT JOIN categories c ON c.id=p.category_id LEFT JOIN suppliers s ON s.id=p.supplier_id "
        f"WHERE {where} ORDER BY p.name",
        params
    ).fetchall()
    transactions = []
    if report in ("sales","purchases","movements"):
        movement = {"sales":"Sale","purchases":"Purchase","movements":None}[report]
        tparams = [bid]
        twheres = ["t.business_id=?"]
        if movement:
            twheres.append("t.movement_type=?")
            tparams.append(movement)
        if start:
            twheres.append("t.transaction_date>=?")
            tparams.append(start)
        if end:
            twheres.append("t.transaction_date<=?")
            tparams.append(end)
        if product_id:
            twheres.append("t.product_id=?")
            tparams.append(product_id)
        if category:
            twheres.append("p.category_id=?")
            tparams.append(category)
        transactions = db.execute(
            "SELECT t.*, p.name AS product_name, p.sku FROM inventory_transactions t "
            "JOIN products p ON p.id=t.product_id "
            f"WHERE {' AND '.join(twheres)} ORDER BY t.transaction_date DESC,t.id DESC",
            tparams
        ).fetchall()
    categories = db.execute("SELECT * FROM categories WHERE business_id=? ORDER BY name",(bid,)).fetchall()
    all_products = db.execute("SELECT id,name FROM products WHERE business_id=? ORDER BY name",(bid,)).fetchall()
    return render_template("reports.html", report=report, products=products, transactions=transactions,
                           categories=categories, all_products=all_products)


@app.route("/reports/export.csv")
@login_required
def export_csv():
    db = get_db()
    bid = session["business_id"]
    report = request.args.get("type","inventory")
    category = request.args.get("category","")
    product_id = request.args.get("product","")
    start = request.args.get("start","")
    end = request.args.get("end","")
    output = io.StringIO()
    writer = csv.writer(output)
    if report in ("sales","purchases","movements"):
        movement = {"sales":"Sale","purchases":"Purchase","movements":None}[report]
        params = [bid]
        where = "t.business_id=?"
        if movement:
            where += " AND t.movement_type=?"
            params.append(movement)
        if start:
            where += " AND t.transaction_date>=?"
            params.append(start)
        if end:
            where += " AND t.transaction_date<=?"
            params.append(end)
        if product_id:
            where += " AND t.product_id=?"
            params.append(product_id)
        if category:
            where += " AND p.category_id=?"
            params.append(category)
        rows = db.execute(
            "SELECT t.*, p.name AS product_name,p.sku FROM inventory_transactions t "
            "JOIN products p ON p.id=t.product_id "
            f"WHERE {where} ORDER BY t.transaction_date DESC",
            params
        ).fetchall()
        writer.writerow(["Transaction ID","Date","Reference","Type","SKU","Product","Quantity","Previous Stock","New Stock","Unit Cost","Selling Price","Customer","Notes"])
        for r in rows:
            writer.writerow([r["id"],r["transaction_date"],r["reference_number"],r["movement_type"],r["sku"],r["product_name"],r["quantity"],r["previous_stock"],r["new_stock"],r["unit_cost"],r["selling_price"],r["customer"],r["notes"]])
    else:
        params = [bid]
        where = "p.business_id=?"
        if category:
            where += " AND p.category_id=?"
            params.append(category)
        if product_id:
            where += " AND p.id=?"
            params.append(product_id)
        rows = db.execute(
            "SELECT p.*, c.name AS category_name FROM products p LEFT JOIN categories c ON c.id=p.category_id "
            f"WHERE {where} ORDER BY p.name",params
        ).fetchall()
        writer.writerow(["SKU","Product","Category","Quantity","Reorder Level","Unit Cost","Inventory Value","Selling Price","Expiration Date"])
        for r in rows:
            writer.writerow([r["sku"],r["name"],r["category_name"],r["quantity"],r["reorder_level"],r["unit_cost"],r["quantity"]*r["unit_cost"],r["selling_price"],r["expiration_date"]])
    output.seek(0)
    return send_file(io.BytesIO(output.getvalue().encode("utf-8-sig")),
                     mimetype="text/csv",
                     as_attachment=True,
                     download_name=f"stockwise-{report}.csv")


@app.route("/settings", methods=["GET","POST"])
@login_required
def settings():
    db = get_db()
    bid = session["business_id"]
    if request.method == "POST":
        db.execute(
            "UPDATE businesses SET name=?,business_type=?,currency=?,reorder_default=?,notification_preferences=? "
            "WHERE id=?",
            (request.form.get("business_name","").strip(),request.form.get("business_type","").strip(),
             request.form.get("currency","JOD"),positive_number(request.form.get("reorder_default","0"),"Default reorder"),
             request.form.get("notification_preferences",""),bid)
        )
        db.execute("UPDATE users SET name=? WHERE id=?",
                   (request.form.get("user_name","").strip(),session["user_id"]))
        db.commit()
        flash("Settings saved.", "success")
    business = db.execute("SELECT * FROM businesses WHERE id=?", (bid,)).fetchone()
    user = db.execute("SELECT * FROM users WHERE id=?", (session["user_id"],)).fetchone()
    return render_template("settings.html", business=business, user=user)


@app.errorhandler(404)
def not_found(error):
    return render_template("error.html", code=404, message="Page not found."), 404


@app.errorhandler(500)
def server_error(error):
    get_db().rollback()
    return render_template("error.html", code=500, message="An unexpected error occurred."), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT","5000")), debug=os.environ.get("FLASK_DEBUG","0")=="1")
