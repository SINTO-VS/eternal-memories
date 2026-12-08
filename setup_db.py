import sqlite3, os

db_path = 'data/memorial.db'
if os.path.exists(db_path):
    conn = sqlite3.connect(db_path)
    conn.execute('''
        CREATE TABLE IF NOT EXISTS visitor_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            ip_address TEXT,
            user_agent TEXT,
            source TEXT
        )
    ''')
    conn.commit()
    conn.close()
    print("Success: Database table created successfully.")
else:
    print("Error: Database not found.")
