from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QSpinBox, QTableWidget


def rows_hold_entries(table: QTableWidget, start: int, default_wells: int) -> bool:
    for row in range(start, table.rowCount()):
        conc = table.cellWidget(row, 2)
        wells = table.cellWidget(row, 3)
        per_plate = table.cellWidget(row, 4)
        if isinstance(conc, QDoubleSpinBox) and conc.isEnabled() and conc.value() != 0:
            return True
        if isinstance(wells, QSpinBox) and wells.value() != default_wells:
            return True
        box = per_plate.findChild(QCheckBox) if per_plate is not None else None
        if box is not None and box.isChecked():
            return True
    return False
