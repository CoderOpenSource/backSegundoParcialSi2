# utils/email_utils.py
import random
import string
import requests
from django.conf import settings


def generar_codigo_verificacion(longitud: int = 6) -> str:
    return ''.join(random.choices(string.digits, k=longitud))


def _enviar_via_brevo(destinatario: str, subject: str, html: str) -> bool:
    url = "https://api.brevo.com/v3/smtp/email"

    payload = {
        "sender": {
            "name": settings.BREVO.get("SENDER_NAME", "SmartCart"),
            "email": settings.BREVO["SENDER_EMAIL"],
        },
        "to": [{"email": destinatario}],
        "subject": subject,
        "htmlContent": html,
    }

    headers = {
        "api-key": settings.BREVO["API_KEY"],
        "accept": "application/json",
        "content-type": "application/json",
    }

    try:
        r = requests.post(url, json=payload, headers=headers, timeout=15)
        r.raise_for_status()
        return True
    except Exception as e:
        print(f"[BREVO] Error al enviar correo a {destinatario}: {e}")
        return False


def enviar_codigo_verificacion(destinatario: str, codigo: str) -> bool:
    subject = "Código de Verificación - SmartCart"

    mensaje_html = f"""
    <html>
      <head>
        <style>
          body {{
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background-color: #f5f7fa;
            padding: 20px;
            color: #333;
          }}
          .container {{
            background-color: #fff;
            max-width: 600px;
            margin: auto;
            padding: 30px;
            border-radius: 12px;
            box-shadow: 0 4px 10px rgba(0,0,0,0.1);
          }}
          .header {{
            text-align: center;
            margin-bottom: 30px;
          }}
          .header h2 {{
            color: #476DFF;
            margin-bottom: 0;
          }}
          .code {{
            font-size: 36px;
            font-weight: bold;
            color: #476DFF;
            text-align: center;
            margin: 20px 0;
          }}
          .footer {{
            margin-top: 30px;
            font-size: 14px;
            color: #777;
            text-align: center;
          }}
        </style>
      </head>
      <body>
        <div class="container">
          <div class="header">
            <img src="https://res.cloudinary.com/dkpuiyovk/image/upload/v1743549971/pngwing.com_36_hkpwth.png" height="60" alt="SmartCart Logo"/>
            <h2>Verifica tu correo</h2>
          </div>
          <p>Hola 👋,</p>
          <p>Gracias por registrarte en <strong>SmartCart</strong>. Para completar tu registro, por favor usa el siguiente código:</p>
          <div class="code">{codigo}</div>
          <p>Este código es válido solo por <strong>10 minutos</strong>. Si no solicitaste esta verificación, puedes ignorar este mensaje.</p>
          <div class="footer">
            &copy; 2025 SmartCart. Todos los derechos reservados.
          </div>
        </div>
      </body>
    </html>
    """

    return _enviar_via_brevo(destinatario, subject, mensaje_html)


def enviar_factura_por_correo(destinatario: str, nombre_cliente: str,
                              numero_factura: str, url_pdf: str) -> bool:
    subject = "📄 Tu factura de compra - SmartCart"

    mensaje_html = f"""
    <html>
      <head>
        <style>
          body {{
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background-color: #f1f3f6;
            padding: 20px;
            color: #333;
          }}
          .container {{
            background-color: #ffffff;
            max-width: 600px;
            margin: auto;
            padding: 30px;
            border-radius: 12px;
            box-shadow: 0 0 10px rgba(0,0,0,0.1);
          }}
          .header {{
            text-align: center;
            margin-bottom: 30px;
          }}
          .header h2 {{
            color: #2F855A;
            margin: 0;
          }}
          .footer {{
            margin-top: 30px;
            font-size: 13px;
            color: #888;
            text-align: center;
          }}
          .cta {{
            margin: 20px 0;
            text-align: center;
          }}
          .cta a {{
            display: inline-block;
            background-color: #38A169;
            color: #ffffff;
            padding: 12px 20px;
            border-radius: 8px;
            text-decoration: none;
            font-weight: bold;
          }}
        </style>
      </head>
      <body>
        <div class="container">
          <div class="header">
            <img src="https://res.cloudinary.com/dkpuiyovk/image/upload/v1743549971/pngwing.com_36_hkpwth.png" height="60" alt="SmartCart Logo"/>
            <h2>🎉 ¡Gracias por tu compra, {nombre_cliente}!</h2>
          </div>
          <p>Tu pedido ha sido confirmado con éxito. Adjuntamos tu factura con el número:</p>
          <p><strong>🧾 Nro. Factura:</strong> {numero_factura}</p>
          <div class="cta">
            <a href="{url_pdf}" target="_blank">📥 Ver/Descargar Factura</a>
          </div>
          <p>Nos comunicaremos contigo pronto para coordinar la entrega. Si tienes dudas, contáctanos respondiendo este correo.</p>
          <div class="footer">
            &copy; 2025 SmartCart. Todos los derechos reservados.
          </div>
        </div>
      </body>
    </html>
    """

    return _enviar_via_brevo(destinatario, subject, mensaje_html)

def enviar_codigo_reset_password(destinatario: str, codigo: str) -> bool:
    """
    Envía un correo con el código para recuperar contraseña usando Brevo.
    """
    subject = "Recuperación de contraseña - SmartCart"

    mensaje_html = f"""
    <html>
      <head>
        <style>
          body {{
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background-color: #f5f7fa;
            padding: 20px;
            color: #333;
          }}
          .container {{
            background-color: #fff;
            max-width: 600px;
            margin: auto;
            padding: 30px;
            border-radius: 12px;
            box-shadow: 0 4px 10px rgba(0,0,0,0.1);
          }}
          .header {{
            text-align: center;
            margin-bottom: 30px;
          }}
          .header h2 {{
            color: #F97316;
            margin-bottom: 0;
          }}
          .code {{
            font-size: 36px;
            font-weight: bold;
            color: #F97316;
            text-align: center;
            margin: 20px 0;
          }}
          .footer {{
            margin-top: 30px;
            font-size: 14px;
            color: #777;
            text-align: center;
          }}
        </style>
      </head>
      <body>
        <div class="container">
          <div class="header">
            <img src="https://res.cloudinary.com/dkpuiyovk/image/upload/v1743549971/pngwing.com_36_hkpwth.png"
                 height="60" alt="SmartCart Logo"/>
            <h2>Recuperación de contraseña</h2>
          </div>
          <p>Hola 👋,</p>
          <p>Hemos recibido una solicitud para restablecer tu contraseña en <strong>SmartCart</strong>.</p>
          <p>Usa el siguiente código para completar el proceso:</p>
          <div class="code">{codigo}</div>
          <p>Este código es válido solo por <strong>10 minutos</strong>. Si tú no solicitaste este cambio,
             puedes ignorar este mensaje.</p>
          <div class="footer">
            &copy; 2025 SmartCart. Todos los derechos reservados.
          </div>
        </div>
      </body>
    </html>
    """

    return _enviar_via_brevo(destinatario, subject, mensaje_html)
