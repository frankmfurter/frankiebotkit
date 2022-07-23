import sqlite3

from datastructures import DBStorable


class DBUpdateError(Exception):
    def __init__(self, message, obj):
        super().__init__(message)
        self.obj = obj


class Cursor:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        self.cursor = self.conn.cursor()
        return self.cursor

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.cursor.close()


class Table:
    def __new__(cls, db, name, data_class):
        if not issubclass(data_class, DBStorable):
            raise TypeError("Tables can only be created for DBStorable objects")
        return super().__new__(cls)

    def __init__(self, db, name: str, data_class: type):
        self.db = db
        self.name = name
        self.data_class = data_class
        self.update_table()

    def create_new_table(self):
        with Cursor(self.db.conn) as cursor:
            cursor.execute('DROP TABLE IF EXISTS ' + self.name)
            cursor.execute('CREATE TABLE ' + self.name + ' (' + self.data_class.get_query_create_columns_string() + ')')
            cursor.execute("pragma journal_mode=wal;")

    def update_table(self):
        with Cursor(self.db.conn) as cursor:
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (self.name,))
            if not cursor.fetchone():
                self.create_new_table()
                return
            cursor.execute("PRAGMA TABLE_INFO(" + self.name + ")")
            columns = [t[1] for t in cursor.fetchall()]
            attributes = self.data_class.get_storable_attributes()
            for attribute, attribute_properties in attributes.items():
                if attribute not in columns:
                    try:
                        cursor.execute("ALTER TABLE " + self.name + " ADD " + attribute + " " + attribute_properties)
                        print("Added new column ", attribute, " to the table ", self.name)
                    except sqlite3.OperationalError as error:
                        print("Can't add column '", attribute + "':", error)
                        print("Creating new table. Corrupted table will be renamed to", self.name + "_corrupted")
                        cursor.execute("DROP TABLE IF EXISTS " + self.name + "_corrupted")
                        cursor.execute("ALTER TABLE " + self.name + " RENAME TO " + self.name + "_corrupted")
                        self.create_new_table()
                        return

    def retrieve_object(self, key):
        with Cursor(self.db.conn) as cursor:
            cursor.execute('SELECT ' + self.data_class.get_query_columns_string() + ' FROM '
                           + self.name + ' WHERE ' + self.data_class.get_primary_key() + ' = ?',
                           (key,))
            res = cursor.fetchone()
            if res:
                return self.data_class(res)
            return None

    def retrieve_table(self):
        with Cursor(self.db.conn) as cursor:
            cursor.execute('SELECT ' + self.data_class.get_query_columns_string() + ' FROM ' + self.name)
            res = cursor.fetchall()
            return res

    def insert_entry(self, obj: DBStorable):
        if not isinstance(obj, self.data_class):
            raise TypeError("Tried to store", type(obj), "but this table can only store", self.data_class)
        with Cursor(self.db.conn) as cursor:
            cursor.execute('INSERT INTO ' + self.name + ' (' + obj.get_query_columns_string()
                           + ') VALUES (' + obj.get_query_values_string() + ')',
                           obj.get_query_values_list())

    def update_entry(self, table: str, obj: DBStorable, key):
        with Cursor(self.db.conn) as cursor:
            cursor.execute('UPDATE ' + table + ' SET ' + obj.get_query_update_string()
                           + ' WHERE ' + obj.get_primary_key() + ' = ?',
                           (*obj.get_query_values_list(), key))

    def store_object(self, obj: DBStorable, key: int = None):
        print('Storing object:', vars(obj))
        if obj.get_primary_key() != 'rowid':
            key = getattr(obj, obj.get_primary_key())
        elif not key:
            raise DBUpdateError("object " + str(obj) + " has no primary key field. "
                                                       "Please supply a key in a function call", obj)
        try:
            data = self.retrieve_object(key)
        except sqlite3.OperationalError:
            print("Error! Updating table:", self.name)
            self.update_table()
            self.store_object(obj, key)
        else:
            if not data:
                print("object not found, inserting:", obj.get_query_values_list())
                self.insert_entry(obj)
            elif data != obj:
                print('object outdated, updating:', obj.get_query_values_list())
                self.update_entry(self.name, obj, key)
            else:
                print("object already stored")
            print('-----------UPDATED-----------')


class DatabaseManager:
    def __init__(self, dbname):
        self.dbname = dbname
        self.conn = sqlite3.connect(self.dbname, check_same_thread=False)

    def __del__(self):
        self.conn.commit()
        self.conn.close()
