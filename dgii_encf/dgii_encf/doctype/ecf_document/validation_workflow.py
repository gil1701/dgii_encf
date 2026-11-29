def run_validate_sign_send(
    has_generated_xml,
    has_signed_xml,
    generate_xml,
    sign_xml,
    persist,
    send,
):
    """Run each local validation step once before transmitting to DGII."""
    if not has_generated_xml:
        generate_xml()
    if not has_signed_xml:
        sign_xml()
    persist()
    return send()