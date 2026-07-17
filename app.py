import os
import sqlite3
from flask import Flask, render_template, request, redirect, url_for, session, flash, g
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = 'vtu_blood_donor_finder_secret_key'
DATABASE = 'blood_donor.db'

# Helper function to get database connection
def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row  # Enables accessing query results by column name
    return db

# Automatic database teardown
@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

# Database initialization
def init_db():
    with app.app_context():
        db = get_db()
        cursor = db.cursor()
        
        # Create users table (holds both Donors and Search Users)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                role TEXT NOT NULL
            );
        ''')
        
        # Create donors table (linked to users table for donors)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS donors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER UNIQUE,
                blood_group TEXT NOT NULL,
                city TEXT NOT NULL,
                phone TEXT NOT NULL,
                availability TEXT NOT NULL DEFAULT 'Available',
                FOREIGN KEY(user_id) REFERENCES users(id)
            );
        ''')
        db.commit()

# --- ROUTES ---

@app.route('/')
def home():
    return render_template('home.html')

# Donor Registration
@app.route('/register/donor', methods=['GET', 'POST'])
def register_donor():
    if request.method == 'POST':
        name = request.form['name'].strip()
        email = request.form['email'].strip()
        password = request.form['password'].strip()
        blood_group = request.form['blood_group'].strip()
        city = request.form['city'].strip()
        phone = request.form['phone'].strip()
        availability = request.form.get('availability', 'Available')

        # Simple security step: hash the password before saving
        hashed_password = generate_password_hash(password)

        db = get_db()
        cursor = db.cursor()
        try:
            # 1. Insert into users table
            cursor.execute(
                "INSERT INTO users (name, email, password, role) VALUES (?, ?, ?, ?)",
                (name, email, hashed_password, 'donor')
            )
            user_id = cursor.lastrowid
            
            # 2. Insert details into donors table
            cursor.execute(
                "INSERT INTO donors (user_id, blood_group, city, phone, availability) VALUES (?, ?, ?, ?, ?)",
                (user_id, blood_group, city, phone, availability)
            )
            db.commit()
            flash("Donor registration successful! Please login.", "success")
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            db.rollback()
            flash("An account with this email already exists.", "danger")
            
    return render_template('register_donor.html')

# Search User Registration
@app.route('/register/searcher', methods=['GET', 'POST'])
def register_searcher():
    if request.method == 'POST':
        name = request.form['name'].strip()
        email = request.form['email'].strip()
        password = request.form['password'].strip()

        hashed_password = generate_password_hash(password)

        db = get_db()
        cursor = db.cursor()
        try:
            # Insert into users table with 'searcher' role
            cursor.execute(
                "INSERT INTO users (name, email, password, role) VALUES (?, ?, ?, ?)",
                (name, email, hashed_password, 'searcher')
            )
            db.commit()
            flash("Search user registration successful! Please login.", "success")
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            db.rollback()
            flash("An account with this email already exists.", "danger")

    return render_template('register_searcher.html')

# Common Login System
@app.route('/login', methods=['GET', 'POST'])
def login():
    # Save target path if user was redirected from a protected route
    next_page = request.args.get('next') or request.form.get('next')
    
    if request.method == 'POST':
        email = request.form['email'].strip()
        password = request.form['password'].strip()

        db = get_db()
        cursor = db.cursor()
        cursor.execute("SELECT * FROM users WHERE email = ?", (email,))
        user = cursor.fetchone()

        if user and check_password_hash(user['password'], password):
            # Store primary user values in session
            session['user_id'] = user['id']
            session['user_name'] = user['name']
            session['user_role'] = user['role']
            
            flash(f"Welcome back, {user['name']}!", "success")
            
            if next_page:
                return redirect(next_page)
            return redirect(url_for('dashboard'))
        else:
            flash("Invalid email or password.", "danger")

    return render_template('login.html', next=next_page)

# Common Logout Route
@app.route('/logout')
def logout():
    session.clear()
    flash("You have logged out successfully.", "success")
    return redirect(url_for('home'))

# Unified Dashboard Route
@app.route('/dashboard')
def dashboard():
    if 'user_id' not in session:
        flash("Please log in to access the dashboard.", "warning")
        return redirect(url_for('login'))

    user_id = session['user_id']
    role = session['user_role']
    db = get_db()
    cursor = db.cursor()

    if role == 'donor':
        # Retrieve donor profile and system statistics
        cursor.execute('''
            SELECT u.name, u.email, d.id as donor_id, d.blood_group, d.city, d.phone, d.availability
            FROM users u
            JOIN donors d ON u.id = d.user_id
            WHERE u.id = ?
        ''', (user_id,))
        profile = cursor.fetchone()
        return render_template('dashboard.html', role=role, profile=profile)
    else:
        # Search User Dashboard profile
        cursor.execute('SELECT * FROM users WHERE id = ?', (user_id,))
        profile = cursor.fetchone()
        return render_template('dashboard.html', role=role, profile=profile)

# Update Availability Route (Only accessible by Donors)
@app.route('/update_availability', methods=['POST'])
def update_availability():
    if 'user_id' not in session or session.get('user_role') != 'donor':
        flash("Access unauthorized.", "danger")
        return redirect(url_for('login'))

    availability = request.form.get('availability', 'Available')
    db = get_db()
    cursor = db.cursor()
    cursor.execute('''
        UPDATE donors
        SET availability = ?
        WHERE user_id = ?
    ''', (availability, session['user_id']))
    db.commit()
    
    flash("Your availability status has been updated.", "success")
    return redirect(url_for('dashboard'))

# Search Donors Route
@app.route('/search')
def search():
    blood_group = request.args.get('blood_group', '').strip()
    city = request.args.get('city', '').strip()

    db = get_db()
    cursor = db.cursor()

    # Query matching donor profiles only. Search-only users will not be listed.
    query = '''
        SELECT d.id, u.name, d.blood_group, d.city, d.availability
        FROM donors d
        JOIN users u ON d.user_id = u.id
        WHERE u.role = 'donor'
    '''
    params = []

    if blood_group:
        query += " AND d.blood_group = ?"
        params.append(blood_group)
    if city:
        query += " AND d.city LIKE ?"
        params.append(f"%{city}%")

    cursor.execute(query, params)
    results = cursor.fetchall()

    return render_template('search.html', results=results, blood_group=blood_group, city=city)

# Protected Donor Details Route
@app.route('/donor/<int:donor_id>')
def donor_details(donor_id):
    # Route guard to restrict guest views
    if 'user_id' not in session:
        flash("Please login to view donor contact details.", "danger")
        return redirect(url_for('login', next=request.path))

    db = get_db()
    cursor = db.cursor()
    cursor.execute('''
        SELECT u.name, u.email, d.blood_group, d.city, d.phone, d.availability
        FROM donors d
        JOIN users u ON d.user_id = u.id
        WHERE d.id = ?
    ''', (donor_id,))
    donor = cursor.fetchone()

    if donor is None:
        flash("Donor record not found.", "danger")
        return redirect(url_for('search'))

    return render_template('donor_details.html', donor=donor)

if __name__ == '__main__':
    init_db()  # Ensures tables are initialized in local directory on start
    app.run(debug=True, port=5000)