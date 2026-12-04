"""Predefined responses, keyed by response_id and language.

These texts are static and contain no guest data, so they can be pre-recorded as audio
(scripts/generate_audio.py) and shown/played without calling any model.
To add a language: add one entry per response_id below.
"""

RESPONSES: dict[str, dict[str, str]] = {
    "WELCOME": {
        "en": "Good evening. I'm the night concierge. How can I help you?",
        "de": "Guten Abend. Ich bin der Nacht-Concierge. Wie kann ich Ihnen helfen?",
        "fr": "Bonsoir. Je suis le concierge de nuit. Comment puis-je vous aider ?",
        "it": "Buonasera. Sono il concierge notturno. Come posso aiutarla?",
    },
    "REQUEST_CREDENTIAL": {
        "en": "I can issue a new room key. Please confirm with the passkey you set up at check-in, "
              "or use your recovery card and PIN. I don't need your name or room number.",
        "de": "Ich kann Ihnen einen neuen Zimmerschlüssel ausstellen. Bitte bestätigen Sie mit dem Passkey "
              "vom Check-in oder mit Ihrer Notfallkarte und PIN. Name oder Zimmernummer brauche ich nicht.",
        "fr": "Je peux émettre une nouvelle clé. Veuillez confirmer avec la clé d'accès (passkey) créée à "
              "l'enregistrement, ou avec votre carte de secours et votre code PIN. Je n'ai pas besoin de votre "
              "nom ni de votre numéro de chambre.",
        "it": "Posso emettere una nuova chiave. Confermi con la passkey creata al check-in, oppure con la "
              "tessera di emergenza e il PIN. Non mi servono il suo nome né il numero della camera.",
    },
    "REQUEST_RECOVERY_CARD": {
        "en": "No problem. You can use the recovery card you received at check-in: enter the code printed "
              "on it and your 4-digit PIN. If you don't have the card, please ask for staff.",
        "de": "Kein Problem. Sie können die Notfallkarte vom Check-in verwenden: Geben Sie den aufgedruckten "
              "Code und Ihre 4-stellige PIN ein. Ohne Karte wenden Sie sich bitte an das Personal.",
        "fr": "Pas de problème. Utilisez la carte de secours reçue à l'enregistrement : saisissez le code "
              "imprimé et votre code PIN à 4 chiffres. Sans la carte, veuillez demander le personnel.",
        "it": "Nessun problema. Può usare la tessera di emergenza ricevuta al check-in: inserisca il codice "
              "stampato e il PIN a 4 cifre. Se non ha la tessera, chieda al personale.",
    },
    "PRIVACY_INFO": {
        "en": "I only use what is needed for your request. Your passkey stays on your device, "
              "this conversation is deleted after verification, and you will get a privacy receipt.",
        "de": "Ich verwende nur, was für Ihre Anfrage nötig ist. Ihr Passkey bleibt auf Ihrem Gerät, "
              "dieses Gespräch wird nach der Verifizierung gelöscht und Sie erhalten eine Datenschutzquittung.",
        "fr": "J'utilise uniquement ce qui est nécessaire à votre demande. Votre passkey reste sur votre appareil, "
              "cette conversation est supprimée après la vérification et vous recevez un reçu de confidentialité.",
        "it": "Uso solo ciò che serve per la sua richiesta. La passkey resta sul suo dispositivo, "
              "la conversazione viene cancellata dopo la verifica e riceverà una ricevuta privacy.",
    },
    "SUCCESS": {
        "en": "Thank you, you're verified. Your new room key is active and the old one no longer works.",
        "de": "Danke, Sie sind verifiziert. Ihr neuer Zimmerschlüssel ist aktiv, der alte funktioniert nicht mehr.",
        "fr": "Merci, vous êtes vérifié. Votre nouvelle clé est active et l'ancienne ne fonctionne plus.",
        "it": "Grazie, verifica completata. La nuova chiave è attiva e quella vecchia non funziona più.",
    },
    "RETRY": {
        "en": "That didn't work. Please try again, or ask for staff.",
        "de": "Das hat nicht geklappt. Bitte versuchen Sie es erneut oder wenden Sie sich an das Personal.",
        "fr": "Cela n'a pas fonctionné. Veuillez réessayer ou demander le personnel.",
        "it": "Non ha funzionato. Riprovi oppure chieda al personale.",
    },
    "ESCALATE": {
        "en": "I'll pass your request to our staff. They will verify you in person and can give you a new key "
              "and a new recovery card.",
        "de": "Ich gebe Ihre Anfrage an unser Personal weiter. Dort werden Sie persönlich verifiziert und erhalten "
              "einen neuen Schlüssel und eine neue Notfallkarte.",
        "fr": "Je transmets votre demande à notre personnel, qui vous vérifiera en personne et pourra vous remettre "
              "une nouvelle clé et une nouvelle carte de secours.",
        "it": "Inoltro la sua richiesta al personale, che la verificherà di persona e potrà darle una nuova chiave "
              "e una nuova tessera di emergenza.",
    },
    "DENIED": {
        "en": "I can't do that. Access can only be restored for your own reservation after verification.",
        "de": "Das kann ich nicht tun. Zugang kann nur für Ihre eigene Reservierung nach einer Verifizierung wiederhergestellt werden.",
        "fr": "Je ne peux pas faire cela. L'accès ne peut être rétabli que pour votre propre réservation, après vérification.",
        "it": "Non posso farlo. L'accesso può essere ripristinato solo per la sua prenotazione, dopo la verifica.",
    },
    "CLARIFY": {
        "en": "Sorry, I didn't understand. Is your room key not working, or do you need to speak to staff?",
        "de": "Entschuldigung, das habe ich nicht verstanden. Funktioniert Ihr Zimmerschlüssel nicht, oder möchten Sie mit dem Personal sprechen?",
        "fr": "Désolé, je n'ai pas compris. Votre clé ne fonctionne pas, ou souhaitez-vous parler au personnel ?",
        "it": "Mi scusi, non ho capito. La chiave non funziona o desidera parlare con il personale?",
    },
}

LANGUAGES = sorted({lang for texts in RESPONSES.values() for lang in texts})
DEFAULT_LANGUAGE = "en"


def text(response_id: str, language: str) -> str:
    texts = RESPONSES[response_id]
    return texts.get(language) or texts[DEFAULT_LANGUAGE]
