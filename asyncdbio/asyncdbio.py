import logging

import aiosqlite

from .dbstorable import DBStorable

logger = logging.getLogger("bot.database")


class DBUpdateError(Exception):
    def __init__(self, message, obj):
        super().__init__(message)
        self.obj = obj


class ACursor:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        self.cursor = await self.conn.cursor()
        return self.cursor

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.cursor.close()


class Connection:
    def __init__(self, dbname):
        self.dbname = dbname

    async def __aenter__(self):
        self.conn = await aiosqlite.connect(self.dbname, check_same_thread=False)
        self.cursor = await self.conn.cursor()
        return self.cursor

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.cursor.close()
        await self.conn.commit()
        await self.conn.close()


class Table:
    def __new__(cls, db, name, data_class):
        if not issubclass(data_class, DBStorable):
            raise TypeError("Tables can only be created for DBStorable objects")
        return super().__new__(cls)

    def __init__(self, db, name: str, data_class: type):
        self.db = db
        self.name = name
        self.data_class = data_class

    async def create_new_table(self):
        async with Connection(self.db.dbname) as cursor:
            await cursor.execute(f"DROP TABLE IF EXISTS {self.name}")
            await cursor.execute(
                f'CREATE TABLE {self.name} ({self.data_class.get_query_create_columns_string()})')
            await cursor.execute("pragma journal_mode=wal;")

    async def update_table(self):
        async with Connection(self.db.dbname) as cursor:
            await cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (self.name,))
            if not await cursor.fetchone():
                await self.create_new_table()
                return
            await cursor.execute(f"PRAGMA TABLE_INFO({self.name})")
            columns = [t[1] for t in await cursor.fetchall()]
            attributes = self.data_class.get_storable_attributes()
            for attribute, attribute_properties in attributes.items():
                if attribute not in columns:
                    try:
                        await cursor.execute(f"ALTER TABLE {self.name} ADD {attribute} {attribute_properties}")
                        logger.info(f"Added new column {attribute} to the table {self.name}")
                    except aiosqlite.OperationalError as error:
                        logger.warning(f"Can't add column '{attribute}':", error)
                        logger.warning(f"Creating new table. Corrupted table will be renamed to {self.name}_corrupted")
                        await cursor.execute(f"DROP TABLE IF EXISTS {self.name}_corrupted")
                        await cursor.execute(f"ALTER TABLE {self.name} RENAME TO {self.name}_corrupted")
                        await self.create_new_table()
                        return

    async def remove_object(self, key):
        async with Connection(self.db.dbname) as cursor:
            return await self._remove_entry(cursor, key)

    async def retrieve_raw(self, key):
        async with Connection(self.db.dbname) as cursor:
            await cursor.execute(f"SELECT {self.data_class.get_query_columns_string(True)} FROM {self.name} WHERE "
                                 f"{self.data_class.get_primary_key()} = ?",
                                 (key,))
            return await cursor.fetchone()

    async def retrieve_object(self, key):
        async with Connection(self.db.dbname) as cursor:
            return await self._retrieve_entry(cursor, key)

    async def retrieve_objects(self, criteria=None) -> list:
        async with Connection(self.db.dbname) as cursor:
            criteria_string = f" WHERE {criteria}" if criteria else ""
            await cursor.execute(
                f"SELECT {self.data_class.get_query_columns_string(True)} FROM {self.name}" + criteria_string)
            data = await cursor.fetchall()
            res = []
            for obj in data:
                res.append(self.data_class().load_from_tuple(obj))
            return res

    async def retrieve_objects_by_datetime(self, start, end) -> list:
        if not start and not end:
            return []
        criteria = ""
        if start:
            criteria += f"date_time >= '{start.isoformat()}'"
            if end:
                criteria += " and "
        if end:
            criteria += f"date_time <= '{end.isoformat()}'"
        return await self.retrieve_objects(criteria)

    async def _retrieve_table(self, cursor):
        await cursor.execute(f"SELECT {self.data_class.get_query_columns_string()} FROM {self.name}")
        res = await cursor.fetchall()
        return res

    async def _insert_entry(self, cursor, obj: DBStorable):
        if not isinstance(obj, self.data_class):
            raise TypeError("Tried to store", type(obj), "but this table can only store", self.data_class)
        await cursor.execute(f"INSERT INTO {self.name} ({obj.get_query_columns_string()}) "
                             f"VALUES ({obj.get_query_values_string()})",
                             obj.get_query_values_list())
        return cursor.lastrowid

    async def _retrieve_entry(self, cursor, key):
        await cursor.execute(f"SELECT {self.data_class.get_query_columns_string(True)} FROM {self.name}"
                             f" WHERE {self.data_class.get_primary_key()} = ?",
                             (key,))
        res = await cursor.fetchone()
        if res:
            return self.data_class().load_from_tuple(res)
        return None

    async def _remove_entry(self, cursor, key):
        await cursor.execute(f"DELETE FROM {self.name} WHERE {self.data_class.get_primary_key()} = ?",
                             (key,))

    async def _update_entry(self, cursor, obj: DBStorable, key):
        if not isinstance(obj, self.data_class):
            raise TypeError("Tried to store", type(obj), "but this table can only store", self.data_class)
        await cursor.execute(f"UPDATE {self.name} SET {obj.get_query_update_string()} "
                             f"WHERE {obj.get_primary_key()} = ?",
                             (*obj.get_query_values_list(), key))

    async def _replace_entry(self, cursor, obj: DBStorable, key):
        if not isinstance(obj, self.data_class):
            raise TypeError("Tried to store", type(obj), "but this table can only store", self.data_class)
        await cursor.execute(f"REPLACE INTO {self.name} ({obj.get_query_columns_string()}) "
                             f"VALUES ({obj.get_query_values_string()})",
                             obj.get_query_values_list())
        return cursor.lastrowid

    async def store_object(self, obj: DBStorable, key: int | None = None):
        async with Connection(self.db.dbname) as cursor:
            logger.debug(f'Storing object: {vars(obj)}')
            if obj.get_primary_key() != 'rowid':
                key = getattr(obj, obj.get_primary_key(), None)
            # elif not key:
            #    raise DBUpdateError("object " + str(obj) + " has no primary key field. "
            #                                              "Please supply a key in a function call", obj)
            if key:
                try:
                    logger.debug(f"replacing object: {obj.get_query_values_list()}")
                    row_id = await self._replace_entry(cursor, obj, key)
                except aiosqlite.OperationalError:
                    logger.error(f"Table misconfigured! Updating table: {self.name}")
                    await self.update_table()
                    row_id = await self.store_object(obj, key)
            else:
                logger.debug(f"inserting new object: {obj.get_query_values_list()}")
                row_id = await self._insert_entry(cursor, obj)
            logger.debug(f"-------object stored with id{row_id}-------")
            return row_id


class DatabaseManager:
    dbname: str

    def __init__(self, dbname: str):
        self.dbname = dbname
        # asyncio.create_task(self.connect())
