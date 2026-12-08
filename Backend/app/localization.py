from contextvars import ContextVar

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

current_language = ContextVar("request_language", default="en")

FRENCH_IMPORT_MESSAGES = {
    "The source document is unavailable. Please upload it again.": "Le document source est indisponible. Téléversez-le à nouveau.",
    "Document analysis failed.": "L’analyse du document a échoué.",
    "Analysis timed out. Use the original Word file to review the draft, or try another model.": "Le délai d’analyse a expiré. Vérifiez le brouillon à l’aide du document Word original ou essayez un autre modèle.",
    "Analysis could not be completed. Review the source and build the draft manually.": "L’analyse n’a pas pu aboutir. Consultez le document source et complétez le brouillon manuellement.",
    "The uploaded file is not a valid DOCX document.": "Le fichier téléversé n’est pas un document DOCX valide.",
    "The DOCX document contains no readable text.": "Le document DOCX ne contient aucun texte lisible.",
    "The document contains too much text to process.": "Le document contient trop de texte pour être traité.",
    "Some AI suggestions needed repair. Review all fields and workflow roles against Word.": "Certaines suggestions de l’IA ont été corrigées. Vérifiez tous les champs et les rôles en comparant avec le document Word.",
    "AI analysis reached its time limit. Review these fields from Word.": "Le délai d’analyse par l’IA a expiré. Vérifiez les champs extraits de Word.",
    "AI analysis could not finish this form. Review these fields from Word.": "L’IA n’a pas pu terminer l’analyse de ce formulaire. Vérifiez les champs extraits de Word.",
    "AI is unavailable. Review these fields from Word.": "L’IA est indisponible. Vérifiez les champs extraits de Word.",
    "AIHubMix returned text that did not match the form schema.": "AIHubMix a renvoyé un résultat incompatible avec le formulaire.",
    "Could not reach AIHubMix.": "Impossible de joindre AIHubMix.",
    "AIHubMix could not generate the forms.": "AIHubMix n’a pas pu générer les formulaires.",
    "AIHubMix could not identify the form boundaries.": "AIHubMix n’a pas pu identifier les limites des formulaires.",
    "No forms were detected in the document.": "Aucun formulaire n’a été détecté dans le document.",
}

FRENCH = {
    **FRENCH_IMPORT_MESSAGES,
    "Not Found": "Ressource introuvable",
    "Method Not Allowed": "Méthode non autorisée",
    "Ask the sender for a new invitation link.": "Demandez un nouveau lien d’invitation à l’expéditeur.",
    "Request a new email code.": "Demandez un nouveau code par e-mail.",
    "That verification code is incorrect.": "Ce code de vérification est incorrect.",
    "The email code could not be sent. Try again in a minute.": "Le code n’a pas pu être envoyé par e-mail. Réessayez dans une minute.",
    "This email code has already been used or expired.": "Ce code a déjà été utilisé ou a expiré.",
    "This invitation link is unavailable.": "Ce lien d’invitation n’est pas disponible.",
    "Too many incorrect attempts. Request a new email code.": "Trop de tentatives incorrectes. Demandez un nouveau code par e-mail.",
    "Verify your email address to open this invitation.": "Vérifiez votre adresse e-mail pour ouvrir cette invitation.",
    "Wait one minute before asking for another code.": "Attendez une minute avant de demander un autre code.",
    "DOCX files must be 20 MB or smaller.": "Les fichiers DOCX ne doivent pas dépasser 20 Mo.",
    "Generation job not found.": "Import introuvable.",
    "Select an AIHubMix model.": "Sélectionnez un modèle AIHubMix.",
    "Template administrator access required.": "Le rôle d’administrateur de modèles est requis.",
    "The Word file is empty.": "Le fichier Word est vide.",
    "This import has no incomplete analysis to retry.": "Cet import ne contient aucune analyse incomplète à relancer.",
    "Upload a .docx document.": "Téléversez un document au format .docx.",
    "Upload a valid .docx document.": "Téléversez un document .docx valide.",
    "This form link has expired, been replaced, or already been submitted.": "Ce lien a expiré, a été remplacé, ou le formulaire a déjà été soumis.",
    "Wait one minute before sending another invitation for this draft.": "Attendez une minute avant d’envoyer une autre invitation pour ce brouillon.",
    "A verified primary email address is required for an HR account.": "Une adresse e-mail principale vérifiée est requise pour un compte RH.",
    "Authentication required.": "Vous devez vous authentifier.",
    "Clerk authentication is not configured on the API.": "L’authentification Clerk n’est pas configurée sur l’API.",
    "Clerk returned an invalid user profile.": "Clerk a renvoyé un profil utilisateur non valide.",
    "Clerk token verification is temporarily unavailable.": "La vérification du jeton Clerk est temporairement indisponible.",
    "Clerk user linking is not configured on the API.": "L’association des comptes Clerk n’est pas configurée sur l’API.",
    "Clerk user lookup could not be completed.": "La recherche du compte Clerk n’a pas pu aboutir.",
    "Clerk user lookup is temporarily unavailable.": "La recherche du compte Clerk est temporairement indisponible.",
    "This HR account is already linked to a different Clerk user.": "Ce compte RH est déjà associé à un autre compte Clerk.",
    "This email address is already linked to another HR account.": "Cette adresse e-mail est déjà associée à un autre compte RH.",
    "Confirm whether each field is required or optional before publishing.": "Confirmez si chaque champ est obligatoire ou facultatif avant la publication.",
    "Give each field a label.": "Donnez un libellé à chaque champ.",
    "Remove attachments for fields hidden by your answers.": "Supprimez les pièces jointes des champs masqués par vos réponses.",
    "Remove unknown or hidden answers.": "Supprimez les réponses aux champs inconnus ou masqués.",
    "Add column labels for {label}.": "Ajoutez les libellés de colonnes pour « {label} ».",
    "Add the available choices for {label}.": "Ajoutez les choix disponibles pour « {label} ».",
    "Check the answer for {label}.": "Vérifiez la réponse à « {label} ».",
    "Confirm whether {label} accepts one choice or several.": "Confirmez si « {label} » accepte un ou plusieurs choix.",
    "Give {label} distinct, non-empty choices.": "Attribuez à « {label} » des choix distincts et non vides.",
    "Please answer {label}.": "Répondez à « {label} ».",
    "Select a valid condition value for {label}.": "Sélectionnez une valeur de condition valide pour « {label} ».",
    "Set a valid preset value for {label}, or clear it.": "Définissez une valeur par défaut valide pour « {label} » ou effacez-la.",
    "The condition for {label} must use an earlier answer field.": "La condition de « {label} » doit utiliser la réponse d’un champ précédent.",
    "Upload the requested attachment for {label}.": "Téléversez la pièce jointe demandée pour « {label} ».",
    "A PDF attachment must be 5 MB or smaller.": "Une pièce jointe PDF ne doit pas dépasser 5 Mo.",
    "A dossier can contain up to five attachments.": "Un dossier peut contenir jusqu’à cinq pièces jointes.",
    "A revision draft already exists. Open it from Templates.": "Un brouillon de révision existe déjà. Ouvrez-le depuis les modèles.",
    "A signature decision could not be verified.": "Une décision de signature n’a pas pu être vérifiée.",
    "A version of this template was saved concurrently.": "Une version de ce modèle a été enregistrée en même temps.",
    "Attachment not found.": "Pièce jointe introuvable.",
    "Attachments cannot be added to this dossier.": "Impossible d’ajouter des pièces jointes à ce dossier.",
    "Choose an email configured as a form validator.": "Choisissez l’adresse e-mail d’un validateur de formulaires configuré.",
    "Dossier not found.": "Dossier introuvable.",
    "Each signature step needs a confirmed role, name and email address.": "Confirmez le rôle, le nom et l’adresse e-mail de chaque signataire.",
    "Every assigned manager must have the HR manager role.": "Chaque gestionnaire désigné doit avoir le rôle de gestionnaire RH.",
    "Keep your email in the assigned manager list when editing a shared template.": "Conservez votre adresse e-mail dans la liste des gestionnaires lorsque vous modifiez un modèle partagé.",
    "Only an authorized HR manager can cancel a dossier.": "Seul un gestionnaire RH autorisé peut annuler un dossier.",
    "Only the assigned validator can decide.": "Seul le validateur désigné peut prendre cette décision.",
    "Only the assigned validator or an authorized HR manager can resend a notification.": "Seul le validateur désigné ou un gestionnaire RH autorisé peut renvoyer une notification.",
    "Only the requester can edit a draft.": "Seul le demandeur peut modifier un brouillon.",
    "Only the requester can remove draft attachments.": "Seul le demandeur peut supprimer des pièces jointes du brouillon.",
    "Only the requester can submit a draft.": "Seul le demandeur peut soumettre un brouillon.",
    "Open the current published version to create a revision.": "Ouvrez la version publiée actuelle pour créer une révision.",
    "Published template not found.": "Modèle publié introuvable.",
    "Save a template draft with a workflow before publishing.": "Enregistrez le brouillon du modèle avec son circuit de validation et de signature avant de le publier.",
    "Signature link is unavailable.": "Le lien de signature n’est pas disponible.",
    "Source file unavailable.": "Fichier source indisponible.",
    "Template not found.": "Modèle introuvable.",
    "The PDF is available once every signer has signed.": "Le PDF est disponible une fois toutes les signatures recueillies.",
    "The active step does not match the recorded decisions.": "L’étape en cours ne correspond pas aux décisions enregistrées.",
    "The assigned validator is unavailable. Contact HR.": "Le validateur désigné est indisponible. Contactez les RH.",
    "The configured workflow changed. Review it before publishing.": "Le circuit a changé. Vérifiez-le avant de publier.",
    "The dossier changed. Reload it and try again.": "Le dossier a changé. Rechargez-le, puis réessayez.",
    "The draft contains unknown fields.": "Le brouillon contient des champs inconnus.",
    "The frozen attachment could not be verified.": "L’intégrité de la pièce jointe verrouillée n’a pas pu être vérifiée.",
    "The frozen dossier could not be verified.": "L’intégrité du dossier verrouillé n’a pas pu être vérifiée.",
    "The published signing workflow is incomplete. Contact HR.": "Le circuit de signature publié est incomplet. Contactez les RH.",
    "The signature record does not match the frozen workflow.": "L’historique des signatures ne correspond pas au circuit verrouillé.",
    "The signer does not match the frozen workflow.": "Le signataire ne correspond pas au circuit verrouillé.",
    "The source preview is unavailable. Download the original Word file to review it.": "L’aperçu du texte source est indisponible. Téléchargez le document Word original pour le consulter.",
    "This dossier cannot be cancelled.": "Ce dossier ne peut pas être annulé.",
    "This dossier has no pending step.": "Ce dossier ne comporte aucune étape en attente.",
    "This dossier is no longer awaiting validation.": "Ce dossier n’est plus en attente de validation.",
    "This draft changed since you reviewed it. Reload before publishing.": "Ce brouillon a changé depuis votre vérification. Rechargez-le avant de le publier.",
    "This draft changed. Reload it before publishing.": "Ce brouillon a changé. Rechargez-le avant de le publier.",
    "This draft was published. Reload the template.": "Ce brouillon a été publié. Rechargez le modèle.",
    "This signature link has expired. Ask the workflow owner for a new link.": "Ce lien de signature a expiré. Demandez un nouveau lien au responsable du dossier.",
    "This signature step is closed.": "Cette étape de signature est terminée.",
    "Upload a PDF attachment.": "Téléversez une pièce jointe PDF.",
    "Upload a readable, unencrypted PDF with at least one page.": "Téléversez un PDF lisible, non chiffré et contenant au moins une page.",
    "Wait one minute before resending.": "Attendez une minute avant de renvoyer la notification.",
    "Dossier awaiting validation": "Dossier en attente de validation",
    "Dossier validation refused": "Validation du dossier refusée",
    "Dossier cancelled": "Dossier annulé",
    "Dossier fully signed": "Dossier entièrement signé",
    "Dossier signature refused": "Signature du dossier refusée",
    "Open the dossier in RH Flow: {link}": "Ouvrez le dossier dans RH Flow : {link}",
    "Signature requested in RH Flow": "Signature demandée dans RH Flow",
    "Form to complete in RH Flow": "Formulaire à remplir dans RH Flow",
    "Open your personal link to review the dossier and sign or refuse:": "Ouvrez votre lien personnel pour consulter le dossier et le signer ou refuser de le signer :",
    "Open your personal link to fill in and submit the form:": "Ouvrez votre lien personnel pour remplir et soumettre le formulaire :",
    "On the page, request a one-time email code to verify your access.": "Sur la page, demandez un code à usage unique par e-mail pour vérifier votre accès.",
    "Your RH Flow verification code": "Votre code de vérification RH Flow",
    "Your one-time verification code is {code}.": "Votre code de vérification à usage unique est {code}.",
    "Enter it on the page you opened from your invitation. It expires in 10 minutes.": "Saisissez-le sur la page ouverte depuis l’invitation. Il expire dans 10 minutes.",
    "Approved responses": "Réponses validées",
    "Row {number}": "Ligne {number}",
    "Signed on {date}": "Signé le {date}",
    "Page {number}": "Page {number}",
    "Attachments kept with the dossier": "Pièces jointes conservées avec le dossier",
    "SHA-256 fingerprint of the approved dossier: {digest}": "Empreinte SHA-256 du dossier validé : {digest}",
    "Yes": "Oui",
    "No": "Non",
    "Template administrator": "Administrateur de modèles",
    "Requester": "Demandeur",
    "Validator": "Validateur",
    "Signer": "Signataire",
    "HR manager": "Gestionnaire RH",
}

VALIDATION_MESSAGES = {
    "missing": "Ce champ est obligatoire.",
    "string_type": "Une chaîne de caractères est attendue.",
    "string_too_long": "La valeur est trop longue.",
    "string_too_short": "La valeur est trop courte.",
    "string_pattern_mismatch": "Le format de cette valeur est incorrect.",
    "literal_error": "Sélectionnez une valeur autorisée.",
    "list_type": "Une liste est attendue.",
    "too_long": "La liste contient trop d’éléments.",
}


def negotiate_language(header: str) -> str:
    ranked = []
    for item in header.split(","):
        tag, *parameters = item.strip().lower().split(";")
        language = tag.split("-", 1)[0].strip()
        if language not in {"en", "fr"}:
            continue
        quality = next((parameter.strip()[2:] for parameter in parameters if parameter.strip().startswith("q=")), "1")
        try:
            weight = float(quality)
        except ValueError:
            continue
        if 0 < weight <= 1:
            ranked.append((weight, language))
    return max(ranked, key=lambda match: match[0])[1] if ranked else "en"


def translate(message: str, *, language: str | None = None, **values) -> str:
    selected = language or current_language.get()
    pattern = FRENCH.get(message, message) if selected == "fr" else message
    return pattern.format(**values) if values else pattern


def translate_import_warning(message: str | None) -> str | None:
    if message and current_language.get() == "fr":
        for english, french in FRENCH_IMPORT_MESSAGES.items():
            message = message.replace(english, french)
    return message


def enable_localization(app: FastAPI) -> None:
    @app.middleware("http")
    async def language_context(request: Request, call_next):
        language = negotiate_language(request.headers.get("Accept-Language", ""))
        marker = current_language.set(language)
        try:
            response = await call_next(request)
            response.headers["Content-Language"] = language
            response.headers.add_vary_header("Accept-Language")
            return response
        finally:
            current_language.reset(marker)

    @app.exception_handler(HTTPException)
    async def localized_http_error(request: Request, exc: HTTPException):
        if current_language.get() == "fr" and isinstance(exc.detail, str):
            exc = HTTPException(exc.status_code, translate(exc.detail), headers=exc.headers)
        return await http_exception_handler(request, exc)

    @app.exception_handler(RequestValidationError)
    async def localized_validation_error(request: Request, exc: RequestValidationError):
        if current_language.get() == "en":
            return await request_validation_exception_handler(request, exc)
        details = [
            {**error, "msg": VALIDATION_MESSAGES.get(error["type"], "Cette valeur est incorrecte.")}
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": jsonable_encoder(details)})
