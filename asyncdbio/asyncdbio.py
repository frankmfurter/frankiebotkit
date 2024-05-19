import asyncio
import logging
from typing import Self

import aiosqlite

logger = logging.getLogger("bot.database")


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


class DatabaseManager:
    dbname: str
    stored_classes = {}
    simple_set_relations = set()
    _instance = None

    def __new__(cls, dbname=None):
        if dbname:
            cls.dbname = dbname
        if not cls._instance:
            cls._instance = super().__new__(cls)
        return cls._instance

    @classmethod
    def connect(cls):
        return Connection(cls.dbname)

    @classmethod
    async def load_objects_from_table(cls, table_name):
        async with cls.connect() as cursor:
            logger.info(f'loading objects from table {table_name}')
            await cursor.execute(f"PRAGMA TABLE_INFO({table_name})")
            columns = [t[1] for t in await cursor.fetchall()]
            await cursor.execute(f'SELECT * FROM {table_name}')
            res = await cursor.fetchall()
            objects = []
            for row in res:
                values = dict(zip(columns, row))
                class_name = values['class_name']
                objects.append(cls.stored_classes[class_name].from_dict(values))
            return objects

    @classmethod
    async def update_tables(cls):
        async with cls.connect() as cursor:
            logger.info('preparing tables')
            await cursor.execute("pragma journal_mode=wal;")
            for stored_class in cls.stored_classes.values():
                logger.debug(f'preparing table {stored_class.__table_name__} for {stored_class}')
                table_name = stored_class.__table_name__
                if not table_name:
                    continue
                await cursor.execute(
                    f"CREATE TABLE IF NOT EXISTS {table_name} "
                    f"(id INTEGER PRIMARY KEY AUTOINCREMENT, class_name TEXT NOT NULL)")

                await cursor.execute(f"PRAGMA TABLE_INFO({table_name})")
                columns = {t[1] for t in await cursor.fetchall()}
                assert {"id", "class_name"} <= columns, (f"invalid table '{table_name}'.\n"
                                                         f"Object tables must have 'id' and 'class_name' columns.\n"
                                                         f"Add them manually or delete table "
                                                         f"to have a valid one created automatically")

                class_fields = set(stored_class.__db_fields__.keys())
                logger.debug(f'existing columns: {columns}')
                logger.debug(f'class fields: {class_fields}')
                missing_columns = class_fields - columns
                logger.debug(f'missing columns: {missing_columns}')
                for missing_column in missing_columns:
                    await cursor.execute(f"ALTER TABLE {table_name} ADD {missing_column}")
                    logger.debug(f"Added new column {missing_column} to the table {table_name}")
            for relation_name in cls.simple_set_relations:
                logger.debug(f'preparing table {relation_name} to store a set relation')
                await cursor.execute(
                    f"CREATE TABLE IF NOT EXISTS {relation_name} "
                    f"(id INTEGER, value, PRIMARY KEY(id, value))")


class Field:

    def __init__(self, save=None, load=None):
        self.save_func = save
        self.load_func = load

    def __set_name__(self, owner, name):
        owner.__db_fields__[name] = self
        self.name = name
        self.private_name = '_' + name

    def __get__(self, obj, owner=None):
        return getattr(obj, self.private_name, None)

    def __set__(self, obj, value):
        setattr(obj, self.private_name, value)

    def convert_to_db_value(self, value):
        if self.save_func:
            return self.save_func(value)
        return value

    def convert_from_db_value(self, value):
        if self.load_func:
            return self.load_func(value)
        return value


class SimpleSetRelation:
    def __set_name__(self, owner, name):
        self.table_name = f'{owner.__name__}_{name}'
        DatabaseManager.simple_set_relations.add(self.table_name)
        self.name = name
        self.owner = owner

    def __get__(self, instance, owner):
        if not instance:
            return self

        field_instance = self._SimpleSetRelation(instance, self)
        setattr(instance, self.name, field_instance)
        return field_instance

    async def load_matching_any(self, *values):
        async with DatabaseManager.connect() as cursor:
            condition = ' OR '.join([f'value = ?'] * len(values))
            await cursor.execute(f"SELECT id FROM {self.table_name} WHERE {condition} GROUP BY id",
                                 values)
            res = await cursor.fetchall()
            return await asyncio.gather(*[self.owner.load(row[0]) for row in res])

    class _SimpleSetRelation:
        def __init__(self, instance, field):
            self.instance = instance
            self.field = field

        async def add(self, *values):
            async with DatabaseManager.connect() as cursor:
                await cursor.executemany(f"REPLACE INTO {self.field.table_name} (id, value) "
                                         f"VALUES ({self.instance.id}, ?)", [(value,) for value in values])

        async def remove(self, *values):
            async with DatabaseManager.connect() as cursor:
                await cursor.executemany(f"DELETE FROM {self.field.table_name} "
                                         f"WHERE id = {self.instance.id} AND value = ?",
                                         [(value,) for value in values])

        async def clear(self):
            async with DatabaseManager.connect() as cursor:
                await cursor.execute(f"DELETE FROM {self.field.table_name} WHERE id = {self.instance.id}")

        async def get_all(self):
            async with DatabaseManager.connect() as cursor:
                await cursor.execute(f"SELECT value FROM {self.field.table_name} WHERE id = {self.instance.id}")
                res = await cursor.fetchall()
                return {row[0] for row in res}

        async def check(self, value):
            async with DatabaseManager.connect() as cursor:
                await cursor.execute(f"SELECT COUNT(*) FROM {self.field.table_name} "
                                     f"WHERE id = {self.instance.id} AND value = ?",
                                     (value,))
                res = await cursor.fetchone()
                return res[0] > 0

        async def set_all(self, source):
            await self.clear()
            await self.add(*source)


class DBStorableMeta(type):
    __db_fields__: dict

    @classmethod
    def __prepare__(metacls, name, bases):
        __db_fields__ = {}
        for base in bases:
            if hasattr(base, '__db_fields__'):
                __db_fields__.update(base.__db_fields__)
        return {
            '__db_fields__': __db_fields__
        }

    def __new__(mcs, *args, **kwargs):
        cls = super().__new__(mcs, *args, **kwargs)
        if not hasattr(cls, '__table_name__'):
            return cls

        DatabaseManager.stored_classes[cls.__name__] = cls
        cls._columns_string = ', '.join(cls.__db_fields__.keys())
        cls._values_placeholder_string = ', '.join(['?'] * len(cls.__db_fields__))

        return cls


class DBStorable(metaclass=DBStorableMeta):
    __db_fields__: dict
    __table_name__: str
    id: int | None = None

    @classmethod
    async def load(cls, row_id) -> Self:
        async with DatabaseManager.connect() as cursor:
            logger.debug(f'loading object id{row_id} of type {cls.__name__} from table {cls.__table_name__}')
            await cursor.execute(f'SELECT id, {cls._columns_string} FROM {cls.__table_name__} WHERE id = {row_id}')
            res = await cursor.fetchone()
            logger.debug(f'retrieved row {res}')
            if res:
                return cls.from_sequence(res)
            return None

    @classmethod
    async def load_all(cls) -> list[Self]:
        async with DatabaseManager.connect() as cursor:
            logger.debug(f'loading objects of type {cls.__name__} from table {cls.__table_name__}')
            await cursor.execute(f'SELECT id, {cls._columns_string} FROM {cls.__table_name__}')
            res = await cursor.fetchall()
            logger.debug(f'retrieved rows {res}')
            objects = []
            for row in res:
                objects.append(cls.from_sequence(row))
            return objects

    @classmethod
    def from_sequence(cls, seq):
        obj = cls()
        obj.id = seq[0]
        for field, value in zip(cls.__db_fields__.values(), seq[1:]):
            field.__set__(obj, field.convert_from_db_value(value))
        return obj

    @classmethod
    def from_dict(cls, source_dict):
        obj = cls()
        obj.id = source_dict['id']
        for field_name, field in cls.__db_fields__.items():
            if field_name in source_dict:
                field.__set__(obj, field.convert_from_db_value(source_dict[field_name]))
        return obj

    @classmethod
    def from_object(cls, from_obj):
        obj = cls()
        obj.id = getattr(from_obj, 'id', None)
        for field_name, field in cls.__db_fields__.items():
            field.__set__(obj, getattr(from_obj, field_name, None))
        return obj

    async def save_to_db(self):
        async with DatabaseManager.connect() as cursor:
            values = [field.convert_to_db_value(field.__get__(self)) for field in self.__db_fields__.values()]
            logger.debug(f'saving object {self} with values: {values}')
            if self.id:
                logger.debug(f'saving object with id {self.id}')
                await cursor.execute(f"REPLACE INTO {self.__table_name__} "
                                     f"(id, class_name, {self._columns_string}) "
                                     f"VALUES ({self.id}, '{self.__class__.__name__}', "
                                     f"{self._values_placeholder_string})",
                                     values)
                return
            logger.debug(f'saving object without id')
            await cursor.execute(f"REPLACE INTO {self.__table_name__} (class_name, {self._columns_string}) "
                                 f"VALUES ('{self.__class__.__name__}', {self._values_placeholder_string})",
                                 values)
            self.id = cursor.lastrowid
            logger.debug(f'new id: {self.id}')

    async def remove_from_db(self):
        async with DatabaseManager.connect() as cursor:
            if not self.id:
                return

            logger.debug(f'deleting object {self} with id {self.id}')
            await cursor.execute(f"DELETE FROM {self.__table_name__} "
                                 f"WHERE id = ?",
                                 (self.id,))

    @classmethod
    async def remove_from_db_by_id(cls, row_id):
        async with DatabaseManager.connect() as cursor:
            logger.debug(f'deleting object with id {row_id}')
            await cursor.execute(f"DELETE FROM {cls.__table_name__} "
                                 f"WHERE id = ?",
                                 (row_id,))
