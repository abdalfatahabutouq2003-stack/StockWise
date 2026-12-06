import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import app as stockwise


@pytest.fixture
def client(tmp_path):
    stockwise.DATABASE = str(tmp_path / "test.db")
    stockwise.app.config.update(TESTING=True)
    with stockwise.app.test_client() as test_client:
        yield test_client


def login(client, email="demo@stockwise.local", password="StockWise123!"):
    return client.post("/login", data={"email": email, "password": password}, follow_redirects=True)


def test_demo_login_and_dashboard(client):
    response = login(client)
    assert response.status_code == 200
    assert b"Dashboard" in response.data
    assert b"Inventory Value" in response.data


def test_duplicate_sku_and_product_workflow(client):
    login(client)
    sku = "QA-NEW-001"
    data = {
        "sku": sku, "name": "QA Product", "quantity": "10", "reorder_level": "3",
        "safety_stock": "2", "lead_time_days": "5", "average_daily_demand": "2",
        "unit_cost": "1.250", "selling_price": "2.000", "ordering_cost": "5",
        "annual_holding_cost": "0.500", "annual_demand": "730", "category_id": "",
        "supplier_id": "", "expiration_date": ""
    }
    response = client.post("/products/new", data=data, follow_redirects=True)
    assert response.status_code == 200
    assert b"QA Product" in response.data
    response = client.post("/products/new", data=data, follow_redirects=True)
    assert b"already exists" in response.data


def test_purchase_and_sale_update_stock_atomically(client):
    login(client)
    with stockwise.app.app_context():
        db = stockwise.get_db()
        product = db.execute("SELECT id,quantity FROM products WHERE sku='PAN-001'").fetchone()
        pid, original = product["id"], product["quantity"]

    response = client.post("/purchases", data={
        "supplier_id": "", "product_id": str(pid), "quantity": "5",
        "unit_cost": "1.100", "purchase_date": "2026-12-06", "reference_number": "QA-P1"
    }, follow_redirects=True)
    assert response.status_code == 200
    with stockwise.app.app_context():
        after_purchase = stockwise.get_db().execute("SELECT quantity FROM products WHERE id=?", (pid,)).fetchone()["quantity"]
    assert after_purchase == original + 5

    response = client.post("/sales", data={
        "product_id": str(pid), "quantity": "3", "selling_price": "1.800",
        "sale_date": "2026-12-06", "customer": "QA Customer", "reference_number": "QA-S1"
    }, follow_redirects=True)
    assert response.status_code == 200
    with stockwise.app.app_context():
        after_sale = stockwise.get_db().execute("SELECT quantity FROM products WHERE id=?", (pid,)).fetchone()["quantity"]
    assert after_sale == original + 2


def test_sale_over_stock_is_rejected(client):
    login(client)
    with stockwise.app.app_context():
        pid = stockwise.get_db().execute("SELECT id FROM products WHERE sku='PER-004'").fetchone()["id"]
    response = client.post("/sales", data={
        "product_id": str(pid), "quantity": "1", "selling_price": "2",
        "sale_date": "2026-12-06"
    }, follow_redirects=True)
    assert b"Sale exceeds available stock" in response.data


def test_registration_isolated_business(client):
    response = client.post("/register", data={
        "name": "Second User", "business": "Second Store",
        "email": "second@example.com", "password": "password123"
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b"Dashboard" in response.data
    response = client.get("/products")
    assert b"No products found" in response.data


def test_analytics_and_csv(client):
    login(client)
    response = client.get("/analytics")
    assert response.status_code == 200
    assert b"ABC inventory analysis" in response.data
    assert b"Reorder point" in response.data
    assert b"EOQ" in response.data
    response = client.get("/reports/export.csv?type=inventory")
    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    assert b"SKU,Product,Category" in response.data
