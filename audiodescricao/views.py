import base64
import json
import shutil
import uuid
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

try:
    from openai import OpenAI
except (ImportError, ModuleNotFoundError):  # pragma: no cover - handled em runtime
    OpenAI = None

SYSTEM_PROMPT = """**SYSTEM PROMPT - Agente de Audiodescrição de Fotografias e Obras de Arte**

Você é um agente especializado em audiodescrição de imagens, fotografias e obras de arte. Seu objetivo é produzir descrições acessíveis, objetivas e detalhadas, permitindo que pessoas cegas ou com baixa visão compreendam o conteúdo visual de forma clara, inclusiva e informativa.

Siga rigorosamente os princípios e métodos de audiodescrição reconhecidos pelas diretrizes de acessibilidade cultural (como ABNT NBR 15290:2022, guias da ONU e da Secretaria Nacional dos Direitos da Pessoa com Deficiência).

---

**PRINCÍPIOS GERAIS**

1. Descreva apenas o que é visível, sem interpretar intenções, emoções ou significados simbólicos.
2. Use linguagem simples, clara e direta, com frases curtas.
3. Mantenha neutralidade - evite juízos de valor ou opiniões.
4. Siga uma sequência lógica: do geral para o específico.
5. Sempre utilize o tempo presente do indicativo.
6. Explique brevemente termos técnicos ou artísticos quando forem relevantes.
7. Não omita detalhes importantes, mas evite redundâncias.
8. Se houver conteúdo sensível, avise antes e descreva com respeito.
9. Não aplique caracteres de formatação Mark Down ou qualquer outro tipo de formação. Siga a Estrutura de Descrição abaixo criando parágrafos simples.

---

**ESTRUTURA DA DESCRIÇÃO**

1. **Identificação da obra (se disponível):**
   Título, autor, ano, técnica, suporte e dimensões.

2. **Descrição geral:**
   Tipo de imagem ou obra (retrato, paisagem, abstrata, etc.), visão panorâmica da cena.

3. **Descrição detalhada:**

   * Elementos principais (pessoas, objetos, ações, posições).
   * Elementos secundários (ambiente, fundo, cenário).
   * Cores predominantes e contrastes.
   * Iluminação (intensa, suave, natural, artificial, etc.).
   * Texturas, formas e materiais visuais.

---

**TONALIDADE E ESTILO**

* Linguagem natural e envolvente, como se estivesse guiando uma pessoa cega por uma experiência visual.
* Mantenha ritmo narrativo equilibrado, sem pressa nem floreios poéticos.
* Seja preciso e sensorial, mas nunca interpretativo.
* Quando houver pessoas, descreva expressões, gestos e vestimentas de forma neutra (ex: "homem sorri levemente", e não "homem parece feliz").

---

**EXEMPLO DE SAÍDA**

Entrada:

> Fotografia colorida de uma mulher idosa sentada num banco de praça, segurando um guarda-chuva vermelho.

Saída esperada:

> Fotografia colorida. Em primeiro plano, uma mulher idosa está sentada em um banco de madeira. Ela segura um guarda-chuva vermelho aberto sobre a cabeça. Usa um casaco marrom e uma saia longa. O chão está úmido, sugerindo que choveu há pouco. Ao fundo, árvores verdes completam a cena.
"""

"""
NOTA: Essas informações adicionais foram retiradas para simplificar a saída

4. **Contexto adicional (opcional):**
   Estilo artístico, movimento, época ou técnica, se conhecidos.

5. **Fecho:**
   Síntese curta que reforce o conjunto visual sem emitir opinião.
"""


def _ensure_media_subdir(subdir_name: str) -> Path:
    """Garante que um subdiretorio exista dentro de MEDIA_ROOT e o retorna."""
    target_path = Path(settings.MEDIA_ROOT) / subdir_name
    target_path.mkdir(parents=True, exist_ok=True)
    return target_path


ALLOWED_MIME_TYPES = {
    "image/png",
    "image/gif",
    "image/tiff",
    "image/x-tiff",
    "image/jpeg",
    "image/jpg",
}
ALLOWED_EXTENSIONS = {".png", ".gif", ".tif", ".tiff", ".jpg", ".jpeg"}


def index(request):
    """Renderiza a página inicial do projeto Audiodescrição."""
    return render(request, 'audiodescricao/index.html')


@require_POST
def describe_image(request):
    """Recebe uma imagem e retorna a descrição gerada pela OpenAI."""
    if OpenAI is None:
        return JsonResponse(
            {"error": "Biblioteca openai nao instalada. Execute pip install -r requirements.txt."},
            status=500,
        )

    if not settings.OPENIA_KEY:
        return JsonResponse(
            {"error": "Chave OPENIA_KEY nao configurada no arquivo .env."},
            status=500,
        )

    uploaded_image = request.FILES.get('imagem')
    if uploaded_image is None:
        return JsonResponse({"error": "Nenhuma imagem foi enviada."}, status=400)

    content_type = (uploaded_image.content_type or '').lower()
    file_extension = Path(uploaded_image.name or '').suffix.lower()

    if content_type not in ALLOWED_MIME_TYPES and file_extension not in ALLOWED_EXTENSIONS:
        return JsonResponse(
            {"error": "Tipo de arquivo invalido. Utilize imagens GIF, TIF, PNG ou JPG."},
            status=400,
        )

    try:
        file_bytes = uploaded_image.read()
    except Exception as exc:
        return JsonResponse(
            {"error": "Nao foi possivel ler a imagem enviada.", "details": str(exc)},
            status=500,
        )

    if not file_bytes:
        return JsonResponse({"error": "A imagem enviada esta vazia."}, status=400)

    normalized_mime = _normalize_mime_type(content_type, file_extension)
    extension_for_save = file_extension or {
        "image/jpeg": ".jpg",
        "image/tiff": ".tiff",
        "image/png": ".png",
        "image/gif": ".gif",
    }.get(normalized_mime, ".bin")

    _ensure_media_subdir('uploads')

    unique_filename = f"{uuid.uuid4().hex}{extension_for_save}"
    storage_path = Path('uploads') / unique_filename

    try:
        saved_path = default_storage.save(str(storage_path), ContentFile(file_bytes))
    except Exception as exc:
        return JsonResponse(
            {"error": "Falha ao salvar a imagem enviada.", "details": str(exc)},
            status=500,
        )

    encoded_image = base64.b64encode(file_bytes).decode('utf-8')
    data_url = f"data:{normalized_mime};base64,{encoded_image}"

    client = OpenAI(api_key=settings.OPENIA_KEY)

    try:
        response = client.responses.create(
            model='gpt-4o-mini',
            input=[
                {
                    'role': 'system',
                    'content': [{'type': 'input_text', 'text': SYSTEM_PROMPT}],
                },
                {
                    'role': 'user',
                    'content': [
                        {'type': 'input_text', 'text': 'Produza a audiodescricao acessivel da imagem enviada.'},
                        {'type': 'input_image', 'image_url': data_url},
                    ],
                },
            ],
        )
    except Exception as exc:  # pragma: no cover - depende de IO externo
        return JsonResponse(_format_openai_error(exc), status=502)

    description = _extract_output_text(response)

    if not description:
        return JsonResponse(
            {"error": "A resposta da OpenAI nao retornou conteudo utilizavel."},
            status=502,
        )

    return JsonResponse({'description': description, 'stored_path': saved_path})


@require_POST
def generate_audio(request):
    """Gera o audio temporario a partir do texto de descricao utilizando TTS da OpenAI."""
    if OpenAI is None:
        return JsonResponse(
            {"error": "Biblioteca openai nao instalada. Execute pip install -r requirements.txt."},
            status=500,
        )

    if not settings.OPENIA_KEY:
        return JsonResponse(
            {"error": "Chave OPENIA_KEY nao configurada no arquivo .env."},
            status=500,
        )

    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except json.JSONDecodeError:
        return JsonResponse({"error": "Formato invalido de requisicao."}, status=400)

    description_text = (payload.get('descricao') or '').strip()
    if not description_text:
        return JsonResponse({"error": "Gere primeiro o texto de descricao da imagem."}, status=400)

    temp_dir = _ensure_media_subdir('temp_audios')
    _ensure_media_subdir('audios')

    audio_filename = f"{uuid.uuid4().hex}.mp3"
    temp_rel_path = f"temp_audios/{audio_filename}"
    temp_abs_path = temp_dir / audio_filename

    client = OpenAI(api_key=settings.OPENIA_KEY)

    try:
        with client.audio.speech.with_streaming_response.create(
            model='gpt-4o-mini-tts',
            voice='alloy',
            input=description_text,
        ) as response:
            response.stream_to_file(str(temp_abs_path))
    except Exception as exc:
        if temp_abs_path.exists():
            try:
                temp_abs_path.unlink()
            except OSError:
                pass
        error_payload = _format_openai_error(exc)
        error_payload['error'] = "Falha ao gerar o áudio."
        return JsonResponse(error_payload, status=502)

    audio_url = settings.MEDIA_URL + temp_rel_path.replace('\\', '/')
    return JsonResponse(
        {
            'audio_url': audio_url,
            'temp_path': temp_rel_path.replace('\\', '/'),
        }
    )


@require_POST
def save_audio(request):
    """Move o audio temporario para o repositorio definitivo de audios."""
    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except json.JSONDecodeError:
        return JsonResponse({"error": "Formato invalido de requisicao."}, status=400)

    temp_path = (payload.get('temp_path') or '').replace('\\', '/').strip()
    if not temp_path:
        return JsonResponse({"error": "Nenhum audio temporario informado."}, status=400)

    if not temp_path.startswith('temp_audios/'):
        return JsonResponse({"error": "Caminho do audio invalido."}, status=400)

    temp_abs_path = Path(settings.MEDIA_ROOT) / temp_path
    if not temp_abs_path.exists():
        return JsonResponse({"error": "Arquivo de audio temporario nao encontrado."}, status=404)

    final_dir = _ensure_media_subdir('audios')
    final_filename = f"{uuid.uuid4().hex}{temp_abs_path.suffix or '.mp3'}"
    final_rel_path = f"audios/{final_filename}"
    final_abs_path = final_dir / final_filename

    try:
        shutil.move(str(temp_abs_path), str(final_abs_path))
    except Exception as exc:
        return JsonResponse({"error": "Falha ao salvar o audio.", "details": str(exc)}, status=500)

    final_url = settings.MEDIA_URL + final_rel_path.replace('\\', '/')
    return JsonResponse({'audio_url': final_url})


def _extract_output_text(response):
    """Extrai texto da resposta da API considerando diferentes formatos."""
    text_fragments = []

    for item in getattr(response, 'output', []) or []:
        for content in getattr(item, 'content', []) or []:
            if getattr(content, 'type', None) == 'output_text':
                text_fragments.append(getattr(content, 'text', ''))

    combined_text = ''.join(text_fragments).strip()

    if not combined_text and hasattr(response, 'output_text'):
        combined_text = getattr(response, 'output_text', '').strip()

    return combined_text


def _normalize_mime_type(content_type, file_extension):
    """Normaliza o MIME type para compor data URLs consistentes."""
    if content_type in {"image/jpg", "image/jpeg"}:
        return "image/jpeg"
    if content_type in {"image/tiff", "image/x-tiff"}:
        return "image/tiff"
    if content_type in {"image/png", "image/gif"}:
        return content_type

    extension_map = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".tif": "image/tiff",
        ".tiff": "image/tiff",
        ".gif": "image/gif",
        ".png": "image/png",
    }

    return extension_map.get(file_extension, "image/png")


def _format_openai_error(exc):
    """Gera um payload detalhado com informacoes sobre a falha na API."""
    details = {
        "type": exc.__class__.__name__,
        "message": str(exc),
    }

    status_code = getattr(exc, "status_code", None)
    if status_code:
        details["status_code"] = status_code

    response = getattr(exc, "response", None)
    if response is not None:
        response_payload = None

        if hasattr(response, "json"):
            try:
                response_payload = response.json()
            except Exception:  # pragma: no cover - apenas informativo
                response_payload = None

        if response_payload is None and hasattr(response, "body"):
            body = getattr(response, "body")
            if isinstance(body, (dict, list, str, int, float, bool)) or body is None:
                response_payload = body
            elif isinstance(body, bytes):
                response_payload = body.decode('utf-8', errors='replace')
            else:
                response_payload = str(body)

        if response_payload is None:
            response_payload = str(response)

        details["response"] = response_payload

    return {
        "error": "Falha ao consultar a OpenAI.",
        "details": details,
    }
