import json

import py_avro_schema

from teamster.libraries.google.directory.schema import (
    Group,
    OrgUnits,
    User,
)

GROUPS_SCHEMA = json.loads(py_avro_schema.generate(py_type=Group, namespace="group"))

ORGUNITS_SCHEMA = json.loads(
    py_avro_schema.generate(py_type=OrgUnits, namespace="orgunits")
)

USERS_SCHEMA = json.loads(py_avro_schema.generate(py_type=User, namespace="user"))

# MEMBERS_SCHEMA = json.loads(py_avro_schema.generate(py_type=Member, namespace="member"))
