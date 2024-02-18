class ObjectClone:
    _clone_attributes = []

    def clone(self, obj: object):
        attributes = self.get_cloned_list()
        for attrib in attributes:
            if hasattr(obj, attrib):
                setattr(self, attrib, getattr(obj, attrib))
        return self

    @classmethod
    def set_cloned_list(cls, attributes):
        cls._clone_attributes = attributes

    @classmethod
    def get_cloned_list(cls):
        return cls._clone_attributes

    def is_clone(self, obj):
        attributes = self.get_cloned_list()
        for attrib in attributes:
            if hasattr(obj, attrib) != hasattr(self, attrib) \
                    or (hasattr(obj, attrib) and getattr(self, attrib) != getattr(obj, attrib)):
                return False
        return True
