"""Official descriptive e-CF names from DGII's e-CF FAQ and Technical Report v1.0."""

ECF_TYPE_LABELS = {
    "31": "Factura de Crédito Fiscal Electrónica",
    "32": "Factura de Consumo Electrónica",
    "33": "Nota de Débito Electrónica",
    "34": "Nota de Crédito Electrónica",
    "41": "Comprobante Electrónico de Compras",
    "43": "Comprobante Electrónico para Gastos Menores",
    "44": "Comprobante Electrónico para Regímenes Especiales",
    "45": "Comprobante Electrónico Gubernamental",
    "46": "Comprobante Electrónico para Exportaciones",
    "47": "Comprobante Electrónico para Pagos al Exterior",
}


def get_ecf_type_description(ecf_type):
    return ECF_TYPE_LABELS.get(str(ecf_type or "").strip(), "")