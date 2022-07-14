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


class DBStorable:
    _storable_attributes = []

    @classmethod
    def set_storable_list(cls, storable_list):
        cls._storable_attributes = storable_list

    @classmethod
    def get_storable_list(cls):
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

    def get_query_values_string(self):
        attributes = self.get_storable_list()
        query_string = ''
        new_item_string = ''
        first = True
        for attribute in attributes:
            if hasattr(self, attribute):
                new_item_string = self.get_attribute_query_string(attribute)
            else:
                new_item_string = 'NULL'
            if first:
                first = False
                query_string += new_item_string
            else:
                query_string += ', ' + new_item_string
        return query_string

    def get_query_update_string(self):
        attributes = self.get_storable_list()
        query_string = ""
        new_item_string = ''
        first = True
        for attribute in attributes:
            if hasattr(self, attribute):
                new_item_string = self.get_attribute_query_string(attribute)
            else:
                new_item_string = 'NULL'
            if first:
                first = False
                query_string += attribute + " = " + new_item_string
            else:
                query_string += ', ' + attribute + " = " + new_item_string
        return query_string

    def load(self, source_dict):
        attributes = self.get_storable_list()
        for attribute in attributes:
            if attribute in source_dict:
                setattr(self, attribute, source_dict[attribute])

    def get_attribute_query_string(self, attribute):
        value = getattr(self, attribute)
        if value is None:
            return 'NULL'
        if isinstance(value, str):
            return "'" + value + "'"

        return str(value)


class BotUser(DBStorable, ObjectClone):
    _clone_attributes = ['id', 'first_name', 'last_name', 'username']
    _storable_attributes = ['id', 'first_name', 'last_name', 'username']

    def __init__(self, obj=None):
        if obj is not None:
            if isinstance(obj, dict):
                self.load(obj)
            else:
                self.clone(obj)

    def __eq__(self, other):
        attributes = self.get_storable_list()
        for attribute in attributes:
            if hasattr(self, attribute) != hasattr(other, attribute) \
                    or hasattr(self, attribute) \
                    and getattr(self, attribute) != getattr(other, attribute):
                return False
        return True
