"""Standardparameter neuer Vorlagen; ihre Rechenwirkung wird in der Bedarfsberechnung gelesen."""

# Vorbelegung neuer Run-Zeilen; Anzahl Kurven und Curve Controls bleiben bewusst leer (je Studie verschieden)
STANDARD_RUN_DEFAULTS: dict[str, int] = {"calib_points": 12, "calib_replicates": 2, "cc_replicates": 2}

STANDARD_PARAMETERS: list[dict] = [
    {
        "key": "general_buffer_pct",
        "label": "Allgemeiner Buffer",
        "datatype": "decimal",
        "unit": "%",
        "default_value": "0",
        "effect": "general_buffer_pct",
    },
    {
        "key": "sample_diluent_ul",
        "label": "Sample Diluent gesamt (nur Proben)",
        "datatype": "decimal",
        "unit": "µl",
        "default_value": None,
        "effect": "sample_diluent_ul",
    },
    {
        "key": "rounding_level",
        "label": "Aufrundungsebene",
        "datatype": "choice",
        "choices": ["study", "lot", "timepoint", "condition", "timepoint_condition", "run", "block", "instrument", "device_type"],
        "default_value": "study",
        "effect": "rounding_level",
    },
    {
        "key": "round_to",
        "label": "Aufrunden auf",
        "datatype": "choice",
        "choices": ["package", "material_unit", "consumption_unit"],
        "default_value": "package",
        "effect": "round_to",
    },
]
