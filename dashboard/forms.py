from django import forms

MAX_UPLOAD_BYTES = 5 * 1024 * 1024


class TransactionUploadForm(forms.Form):
    file = forms.FileField(
        label="Transaction CSV or Excel workbook",
        help_text="Upload a raw or already-scored .csv file, or an .xlsx workbook.",
        widget=forms.ClearableFileInput(
            attrs={"accept": ".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
        ),
    )
    confirm_cloud_processing = forms.BooleanField(
        required=False,
        label="I agree to send transaction features to my configured cloud AI provider.",
    )

    def __init__(self, *args, cloud_enabled: bool = False, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.cloud_enabled = cloud_enabled
        self.fields["confirm_cloud_processing"].required = cloud_enabled

    def clean_file(self):
        uploaded_file = self.cleaned_data["file"]
        if not uploaded_file.name.lower().endswith((".csv", ".xlsx")):
            raise forms.ValidationError("Upload a .csv or .xlsx file.")
        if uploaded_file.size > MAX_UPLOAD_BYTES:
            raise forms.ValidationError("The file must be 5 MB or smaller.")
        return uploaded_file
