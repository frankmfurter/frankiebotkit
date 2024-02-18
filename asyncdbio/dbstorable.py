
def merge_parent_class_attributes(cls, attribute_name):
    parent_attribute = {}
    for base_class in reversed(cls.__bases__):
        if hasattr(base_class, attribute_name):
            attribute = getattr(base_class, attribute_name)
            if isinstance(attribute, dict):
                parent_attribute |= attribute
    if hasattr(cls, attribute_name):
        attribute = getattr(cls, attribute_name)
        if isinstance(attribute, dict):
            parent_attribute |= attribute
    return parent_attribute


def db_storable(cls):
    cls._storable_attributes = merge_parent_class_attributes(cls, "_storable_attributes")
    cls._attribute_savers = merge_parent_class_attributes(cls, "_attribute_savers")
    cls._attribute_loaders = merge_parent_class_attributes(cls, "_attribute_loaders")
    cls._primary_key = 'rowid'
    for key, value in cls._storable_attributes.items():
        if 'PRIMARY KEY' in value:
            cls._primary_key = key
            break
    if not issubclass(cls, DBStorable):
        class Wrapper(cls, DBStorable):
            pass

        cls = Wrapper
    return cls


class DBStorable:
    rowid: int
    _storable_attributes = {}
    _attribute_savers = {}
    _attribute_loaders = {}
    _primary_key = 'rowid'

    @classmethod
    def set_storable_attributes(cls, storable_attributes: dict):
        cls._storable_attributes = storable_attributes

    @classmethod
    def get_primary_key(cls):
        return cls._primary_key

    @classmethod
    def get_storable_attributes(cls):
        return cls._storable_attributes

    @classmethod
    def get_query_columns_string(cls, include_rowid=False):
        """
        Produces a string of column names to use in a query
        :param include_rowid: whether to include 'rowid' as the first column
        :return:
        """
        query_string = include_rowid and 'rowid' or ''
        first = not include_rowid
        for attribute in cls._storable_attributes:
            if first:
                first = False
                query_string += attribute
            else:
                query_string += f', {attribute}'
        return query_string

    @classmethod
    def get_query_create_columns_string(cls):
        """
        Produces a string of column names and their attributes
        :return:
        """
        query_string = ''
        first = True
        for attribute, attribute_properties in cls._storable_attributes.items():
            if first:
                first = False
                query_string += f'{attribute} {attribute_properties}'
            else:
                query_string += f', {attribute} {attribute_properties}'
        return query_string

    @classmethod
    def get_storable_count(cls):
        return len(cls._storable_attributes)

    def __repr__(self):
        res = self.__class__.__name__ + ": { rowid: " + str(self.rowid) + ", "
        for attribute in self._storable_attributes:
            res += f"{attribute}: {str(getattr(self, attribute, None))}, "
        res += "}"
        return res

    def convert_attr_to_storable(self, attribute):
        """
        Retrieves the specified attribute and applies conversion func if needed
        :param attribute:
        :return:
        """
        if not hasattr(self, attribute):
            return None
        value = getattr(self, attribute)
        if attribute in self._attribute_savers:
            value = self._attribute_savers[attribute](value)
        return value

    def get_query_values_list(self):
        """
        Produces a list of values that have to be stored
        :return:
        """
        attributes = self.get_storable_attributes()
        query_list = []
        for attribute in attributes:
            query_list.append(self.convert_attr_to_storable(attribute))
        return query_list

    def get_query_values_string(self):
        """
        Produces a string of values that have to be stored
        :return:
        """
        attributes_count = self.get_storable_count()
        if attributes_count > 0:
            return '?' + ', ?' * (attributes_count - 1)
        else:
            return ''

    def get_query_update_string(self):
        """
        Produces a string of 'attribute = ?' items to use in an update query
        :return:
        """
        attributes = self.get_storable_attributes()
        query_string = ""
        first = True
        for attribute in attributes:
            if first:
                first = False
                query_string += f"{attribute} = ?"
            else:
                query_string += f", {attribute} = ?"
        return query_string

    def load_from_tuple(self, source_tuple):
        attributes = self.get_storable_attributes()
        self.rowid = source_tuple[0]
        for attribute, value in zip(attributes, source_tuple[1:]):
            if attribute in self._attribute_loaders and value is not None:
                value = self._attribute_loaders[attribute](value)
            setattr(self, attribute, value)
        return self

    def load_from_dict(self, source_dict):
        attributes = self.get_storable_attributes()
        for attribute in attributes:
            if attribute in source_dict:
                setattr(self, attribute, source_dict[attribute])
        return self

    def __eq__(self, other):
        attributes = self.get_storable_attributes()
        for attribute in attributes:
            if hasattr(self, attribute) != hasattr(other, attribute) \
                    or getattr(self, attribute, None) != getattr(other, attribute, None):
                return False
        return True
