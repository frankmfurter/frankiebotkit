import datetime


class ObjectClone:
    _clone_attributes = []

    def clone(self, obj: object):
        attributes = self.get_cloned_list()
        for attrib in attributes:
            if hasattr(obj, attrib):
                setattr(self, attrib, getattr(obj, attrib))

    @classmethod
    def set_cloned_list(cls, attributes):
        cls._clone_attributes = attributes

    @classmethod
    def get_cloned_list(cls):
        return cls._clone_attributes


class StorableAttributes(dict):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.primary_key = 'rowid'
        for key, value in self.items():
            if 'PRIMARY KEY' in value:
                self.primary_key = key
                break


class DBStorable:
    _storable_attributes = StorableAttributes({})
    _attribute_converters = ({})

    @classmethod
    def set_storable_attributes(cls, storable_attributes: dict):
        cls._storable_attributes = StorableAttributes(storable_attributes)

    @classmethod
    def get_primary_key(cls):
        return cls._storable_attributes.primary_key

    @classmethod
    def get_storable_attributes(cls):
        return cls._storable_attributes

    @classmethod
    def get_query_columns_string(cls):
        query_string = ''
        first = True
        for attribute in cls._storable_attributes:
            if first:
                first = False
                query_string += attribute
            else:
                query_string += ', ' + attribute
        return query_string

    @classmethod
    def get_query_create_columns_string(cls):
        query_string = ''
        first = True
        for attribute, attribute_properties in cls._storable_attributes.items():
            if first:
                first = False
                query_string += attribute + ' ' + attribute_properties
            else:
                query_string += ', ' + attribute + ' ' + attribute_properties
        return query_string

    @classmethod
    def get_storable_count(cls):
        return len(cls._storable_attributes)

    def convert_attr_to_storable(self, attribute):
        if not hasattr(self, attribute):
            return None
        value = getattr(self, attribute)
        if attribute in self._attribute_converters:
            value = self._attribute_converters[attribute](value)
        return value

    def get_query_values_list(self):
        attributes = self.get_storable_attributes()
        query_list = []
        for attribute in attributes:
            query_list.append(self.convert_attr_to_storable(attribute))
        return query_list

    def get_query_values_string(self):
        attributes_count = self.get_storable_count()
        if attributes_count > 0:
            return '?' + ', ?' * (attributes_count - 1)
        else:
            return ''

    def get_query_update_string(self):
        attributes = self.get_storable_attributes()
        query_string = ""
        first = True
        for attribute in attributes:
            if first:
                first = False
                query_string += attribute + " = ?"
            else:
                query_string += ', ' + attribute + " = ?"
        return query_string

    def load_from_tuple(self, source_tuple):
        attributes = self.get_storable_attributes()
        for attribute, value in zip(attributes, source_tuple):
            setattr(self, attribute, value)

    def load_from_dict(self, source_dict):
        attributes = self.get_storable_attributes()
        for attribute in attributes:
            if attribute in source_dict:
                setattr(self, attribute, source_dict[attribute])

    def __eq__(self, other):
        attributes = self.get_storable_attributes()
        for attribute in attributes:
            if hasattr(self, attribute) != hasattr(other, attribute) \
                    or getattr(self, attribute, None) != getattr(other, attribute, None):
                return False
        return True


class BotUser(DBStorable, ObjectClone):
    _clone_attributes = ['id', 'first_name', 'last_name', 'username']
    _storable_attributes = StorableAttributes({
        'id': 'INTEGER PRIMARY KEY',
        'first_name': 'TEXT',
        'last_name': 'TEXT',
        'username': 'TEXT'
    })

    def __init__(self, obj=None):
        if obj is not None:
            if isinstance(obj, tuple):
                self.load_from_tuple(obj)
            else:
                self.clone(obj)


class TextReminder(DBStorable):
    _storable_attributes = StorableAttributes({
        'user_id': 'INTEGER',
        'text': 'TEXT',
        'datetime': 'TEXT'
    })
    _attribute_converters = {
        'datetime': datetime.datetime.isoformat
    }

    def __init__(self, obj=None, **kwargs):
        if obj is not None and isinstance(obj, tuple):
            self.load_from_tuple(obj)
        else:
            print("creating from dict")
            for attribute in self._storable_attributes:
                if attribute in kwargs:
                    print("setting", attribute, "to", kwargs[attribute])
                    setattr(self, attribute, kwargs[attribute])
