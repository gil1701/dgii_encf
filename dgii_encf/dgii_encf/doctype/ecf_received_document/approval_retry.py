INITIAL_TRANSMISSION_STATES = {None, "", "Pendiente", "No configurado"}
RETRYABLE_FAILURE_STATES = {
    "dgii_approval_submission_status": {"Error DGII", "Envío rechazado por DGII"},
    "supplier_approval_delivery_status": {"Error", "No recibido"},
}
UNCERTAIN_TRANSMISSION_STATE = "Envío incierto"


def validate_commercial_approval_retry(status_field, current_status, confirm_uncertain=False):
    if status_field not in RETRYABLE_FAILURE_STATES:
        raise ValueError("El destino de la aprobación comercial no es válido.")

    if current_status in INITIAL_TRANSMISSION_STATES | RETRYABLE_FAILURE_STATES[status_field]:
        return True

    if current_status == UNCERTAIN_TRANSMISSION_STATE:
        confirmed = confirm_uncertain is True or str(confirm_uncertain).strip().casefold() in {
            "1",
            "true",
            "yes",
        }
        if confirmed:
            return True
        raise ValueError(
            "El envío quedó incierto; se requiere confirmación explícita tras verificarlo con el destinatario."
        )

    raise ValueError(
        "Este envío no se puede repetir desde el estado {0} para evitar duplicados.".format(
            current_status or "vacío"
        )
    )