def run_validate_sign_send(
    has_generated_xml,
    has_signed_xml,
    generate_xml,
    sign_xml,
    persist,
    send,
    query_status=None,
):
    """Run each local validation step once before transmitting to DGII."""
    if not has_generated_xml:
        generate_xml()
    if not has_signed_xml:
        sign_xml()
    persist()
    result = send()
    if query_status and result.get("status") == "Enviado" and result.get("track_id"):
        queried_result = query_status()
        if queried_result:
            queried_result.setdefault("track_id", result["track_id"])
            queried_result["submission_message"] = result.get("message")
            return queried_result
    return result


def poll_dgii_status_until_terminal(initial_result, query_status, wait, attempts=5, interval=5):
    """Poll a submitted e-CF while DGII has not returned a final status."""
    result = initial_result or {}
    track_id = result.get("track_id")
    pending_statuses = {"Envío incierto", "Enviado", "En proceso", "No encontrado"}
    if result.get("status") not in pending_statuses or (
        not track_id and result.get("status") not in {"Envío incierto", "No encontrado"}
    ):
        return result

    for _ in range(attempts):
        wait(interval)
        queried_result = query_status()
        if not queried_result:
            continue
        if track_id:
            queried_result.setdefault("track_id", track_id)
        queried_result.setdefault("submission_message", result.get("submission_message") or result.get("message"))
        result = queried_result
        if result.get("status") not in pending_statuses:
            break

    return result


def process_pending_status_checks(
    document_names,
    query_status,
    commit,
    rollback,
    log_error,
    on_success=None,
    on_failure=None,
):
    """Check every pending document independently so one failure does not stop the batch."""
    checked = 0
    failed = 0
    for name in document_names:
        try:
            result = query_status(name)
            if on_success:
                on_success(name, result)
            commit()
            checked += 1
        except Exception as error:
            rollback()
            if on_failure:
                try:
                    on_failure(name, error)
                    commit()
                except Exception as schedule_error:
                    rollback()
                    log_error(name, schedule_error)
            log_error(name, error)
            failed += 1
    return {"checked": checked, "failed": failed}