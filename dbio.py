import sqlite3
from pathlib import Path

from datastructures import BotUser


class Connection:
    def __init__(self, dbname):
        self.dbname = dbname

    def __enter__(self):
        self.conn = sqlite3.connect(self.dbname, check_same_thread=False)
        self.cursor = self.conn.cursor()
        return self.cursor

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.conn.commit()
        self.cursor.close()
        self.conn.close()


class DatabaseManager:
    def __init__(self, dbname):
        self.dbname = dbname
        try:
            Path(f"./{dbname}").resolve(strict=True)
        except FileNotFoundError:
            print("Database not found or not configured, trying to create a new one.")
            try:
                self.init_users_table()
            except Exception as e:
                print("Error when creating database : ", e.__repr__(), e.args)
                pass
            else:
                print("Success.")

    def init_users_table(self):
        with Connection(self.dbname) as conn:
            conn.execute(
                '''CREATE TABLE users (id integer primary key, 
                first_name text, last_name text, username text)''')
            conn.execute("pragma journal_mode=wal;")

    def get_all_users(self):
        with Connection(self.dbname) as conn:
            conn.execute('SELECT user_id, first_name, last_name, username FROM users')
            res = conn.fetchall()
            return res

    def get_user(self, user_id):
        with Connection(self.dbname) as conn:
            conn.execute('SELECT ? FROM users WHERE id = ?', (BotUser.get_query_columns_string(), user_id))
            res = conn.fetchall()
            return res

    def update_user(self, user: BotUser):
        print('Updating user:', vars(user))
        with Connection(self.dbname) as conn:
            try:
                print('Checking table for user:', user.id)
                data = self.get_user(user.id)
            except sqlite3.OperationalError:
                print("Error! Updating table: users")
                self.update_table('users', BotUser)
            print('Data retrieved:', data)
            if not data:
                print("User not found, inserting :", user.get_query_columns_string(), user.get_query_values_string())
                conn.execute('INSERT INTO users (' + user.get_query_columns_string() + ') VALUES (' + user.get_query_values_string() + ')')
            else:
                old_user = BotUser(data)
                print('User found:', vars(old_user))
                if old_user != user:
                    print('User outdated, updating: ', user.get_query_update_string())
                    conn.execute('UPDATE users SET ' + user.get_query_update_string() + ' WHERE id = ?', (user.id,))

    def update_table(self, table_name, data_class):
        pass
