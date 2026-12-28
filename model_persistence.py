"""Validation of field-name JSON written by flows and scheduled jobs."""

from __future__ import annotations

from copy import deepcopy
from inspect import signature
from typing import Annotated, Any, get_args, get_origin

from pydantic import AliasChoices, AliasPath, BaseModel

_HAS_BY_NAME = "by_name" in signature(BaseModel.model_validate).parameters


def _paths(field, name):
    alias = field.validation_alias
    if alias is None:
        alias = field.alias if field.alias is not None else name
    choices = alias.choices if isinstance(alias, AliasChoices) else [alias]
    return [choice.path if isinstance(choice, AliasPath) else [choice] for choice in choices]


def _get_path(data, path):
    try:
        for key in path:
            data = data[key]
        return True, data
    except (KeyError, IndexError, TypeError):
        return False, None


def _set_path(data, path, value):
    for index, key in enumerate(path):
        if isinstance(data, list):
            while len(data) <= key:
                data.append(None)
        if index == len(path) - 1:
            data[key] = value
        else:
            child = data.get(key) if isinstance(data, dict) else data[key]
            if child is None:
                child = [] if isinstance(path[index + 1], int) else {}
                data[key] = child
            data = child


def _legacy_input(annotation, data):
    """Translate field names to validation aliases for older Pydantic v2."""
    origin, args = get_origin(annotation), get_args(annotation)
    if origin is Annotated:
        return _legacy_input(args[0], data)
    if origin is list and isinstance(data, list) and args:
        return [_legacy_input(args[0], item) for item in data]
    if origin is dict and isinstance(data, dict) and len(args) == 2:
        return {key: _legacy_input(args[1], value) for key, value in data.items()}
    if args and origin is not None and type(None) in args:
        if data is None:
            return None
        candidates = [arg for arg in args if arg is not type(None)]
        if len(candidates) == 1:
            return _legacy_input(candidates[0], data)
    if not isinstance(annotation, type) or not issubclass(annotation, BaseModel) or not isinstance(data, dict):
        return data
    result = dict(data)
    for name, field in annotation.model_fields.items():
        paths = _paths(field, name)
        for path in paths:
            found, value = _get_path(result, path)
            if found:
                _set_path(result, path, _legacy_input(field.annotation, value))
                break
        else:
            if name in result:
                value = result.pop(name)
                _set_path(result, paths[0], _legacy_input(field.annotation, value))
    return result


def validate_persisted_model(model: type[BaseModel], data: dict[str, Any]):
    if _HAS_BY_NAME:
        return model.model_validate(data, by_name=True)
    return model.model_validate(_legacy_input(model, deepcopy(data)))
