from domain.models import FormDefinition, FieldLocator

FORM_REGISTRY: dict[str, FormDefinition] = {
    "agregar-servicio": FormDefinition(
        name="Agregar Servicio (BANAVIM)",
        url="https://banavim.mujeres.gob.mx/expedientes/{euv}/caso-violencia/{hecho_id}/agregar-seguimiento",
        submit_selector="#botonEnviar",
        intercept_pattern="**/agregar-seguimiento",
        fields={
            "fecha_seguimiento": FieldLocator(
                selector="#fecha_seguimiento",
                fill_method="fill",
            ),
            "hora_seguimiento": FieldLocator(
                selector="#hora_seguimiento",
                fill_method="fill",
            ),
            "tipo_id": FieldLocator(
                selector="#tipo_id",
                fill_method="select",
                # No wait_for here — this is the trigger, not the dependent field
            ),
            "servicios_id": FieldLocator(
                selector="#servicios_id",
                fill_method="select",
                # Livewire populates this after tipo_id is selected
                wait_for="#servicios_id option:not([disabled])",
            ),
            "modalidad_servicio_id": FieldLocator(
                selector="#modalidad_servicio_id",
                fill_method="select",
            ),
            "acciones": FieldLocator(
                selector="#acciones",
                fill_method="fill",
            ),
            "observaciones": FieldLocator(
                selector="#observaciones",
                fill_method="fill",
            ),
        },
    )
}
