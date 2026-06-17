import logging
import json
import time
import inspect
from typing import List, Optional, Any, Literal
import httpx

from ai.providers.base_provider import BaseAIProvider
from backend.app.config import settings
from ai.pricing import calculate_cost
from backend.app.database import SessionLocal, request_id_var, correlation_id_var
from shared.models import LLMUsageLog

logger = logging.getLogger("backend")

class OpenRouterAIProvider(BaseAIProvider):
    """Concrete implementation of BaseAIProvider targeting the OpenRouter API.
    Handles HTTP communication, custom headers, timeouts, and error scenarios.
    """

    def __init__(self):
        self.api_key = settings.OPENROUTER_API_KEY.strip() if settings.OPENROUTER_API_KEY else ""
        self.base_url = settings.OPENROUTER_BASE_URL.rstrip('/')
        self.headers = {
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/diogoguedes/editora-globo",
            "X-Title": settings.APP_NAME
        }
        if self.api_key:
            self.headers["Authorization"] = f"Bearer {self.api_key}"
        self.timeout = settings.LLM_TIMEOUT

    async def generate_text(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        response_format: Optional[Literal["json", "text"]] = "text",
        schema: Optional[Any] = None,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None
    ) -> str:
        if not self.api_key:
            raise ValueError("OPENROUTER_API_KEY não está configurada no .env. Adicione a chave para executar chamadas de IA.")
        url = f"{self.base_url}/chat/completions"
        
        messages = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": settings.GENERATION_MODEL,
            "messages": messages,
            "temperature": temperature,
        }

        if max_tokens:
            payload["max_tokens"] = max_tokens

        # If structured output is requested
        if response_format == "json":
            payload["response_format"] = {"type": "json_object"}

        logger.debug(f"Calling OpenRouter chat/completions with model: {settings.GENERATION_MODEL}")
        
        start_time = time.time()
        async with httpx.AsyncClient() as client:
            try:
                response = await client.post(
                    url,
                    headers=self.headers,
                    json=payload,
                    timeout=self.timeout
                )
                
                # Check for HTTP errors
                if response.status_code != 200:
                    error_detail = response.text
                    try:
                        error_json = response.json()
                        error_detail = error_json.get("error", {}).get("message", error_detail)
                    except Exception:
                        pass
                    raise httpx.HTTPStatusError(
                        f"OpenRouter API error (HTTP {response.status_code}): {error_detail}",
                        request=response.request,
                        response=response
                    )
                
                duration_ms = int((time.time() - start_time) * 1000)
                res_data = response.json()
                choices = res_data.get("choices", [])
                if not choices:
                    raise ValueError("Empty response choices returned by OpenRouter API.")
                
                content = choices[0].get("message", {}).get("content", "")
                
                # --- OBSERVABILITY INTEGRATION ---
                # 1. Fallback-safe usage tokens extraction
                usage = res_data.get("usage") or {}
                prompt_tokens = usage.get("prompt_tokens", 0)
                completion_tokens = usage.get("completion_tokens", 0)
                total_tokens = usage.get("total_tokens", prompt_tokens + completion_tokens)
                
                # 2. Dynamic caller agent detection using Stack Frame Inspection
                agent_name = "UnknownAgent"
                for frame_info in inspect.stack():
                    self_obj = frame_info.frame.f_locals.get("self")
                    if self_obj:
                        class_name = self_obj.__class__.__name__
                        if class_name in [
                            "IntentAgent", "RetrievalAgent", "RerankerAgent", "GenerationAgent", "ValidationAgent"
                        ]:
                            agent_name = class_name
                            break
                
                # 3. Cost calculation
                cost_usd = calculate_cost(settings.GENERATION_MODEL, prompt_tokens, completion_tokens)
                
                # 4. Structured Log matching required format
                logger.info(
                    f"[LLM_USAGE]\n"
                    f"agent={agent_name}\n"
                    f"model={settings.GENERATION_MODEL.split('/')[-1] if '/' in settings.GENERATION_MODEL else settings.GENERATION_MODEL}\n"
                    f"prompt_tokens={prompt_tokens}\n"
                    f"completion_tokens={completion_tokens}\n"
                    f"cost_usd={cost_usd}\n"
                    f"latency_ms={duration_ms}"
                )
                
                # 5. Database persistence with completely independent transaction scope
                try:
                    with SessionLocal() as db_session:
                        log_entry = LLMUsageLog(
                            request_id=request_id_var.get(),
                            correlation_id=correlation_id_var.get(),
                            agent_name=agent_name,
                            provider="OpenRouter",
                            model=settings.GENERATION_MODEL,
                            prompt_tokens=prompt_tokens,
                            completion_tokens=completion_tokens,
                            total_tokens=total_tokens,
                            cost_usd=cost_usd,
                            latency_ms=duration_ms
                        )
                        db_session.add(log_entry)
                        db_session.commit()
                except Exception as db_err:
                    logger.error(f"Failed to save LLM usage log to database: {db_err}")
                
                return content.strip()
                
            except httpx.TimeoutException as te:
                logger.error(f"Timeout calling OpenRouter API text generation: {te}")
                raise TimeoutError("O servidor de inteligência artificial demorou muito para responder. Tente novamente.")
            except Exception as e:
                logger.error(f"Error in OpenRouter generate_text: {e}")
                raise e

    async def generate_embedding(self, text: str) -> List[float]:
        if not self.api_key:
            raise ValueError("OPENROUTER_API_KEY não está configurada no .env. Adicione a chave para gerar embeddings.")
        url = f"{self.base_url}/embeddings"
        
        payload = {
            "model": settings.EMBEDDING_MODEL,
            "input": text
        }

        logger.debug(f"Calling OpenRouter embeddings with model: {settings.EMBEDDING_MODEL}")

        async with httpx.AsyncClient() as client:
            try:
                response = await client.post(
                    url,
                    headers=self.headers,
                    json=payload,
                    timeout=self.timeout
                )

                if response.status_code != 200:
                    error_detail = response.text
                    try:
                        error_json = response.json()
                        error_detail = error_json.get("error", {}).get("message", error_detail)
                    except Exception:
                        pass
                    raise httpx.HTTPStatusError(
                        f"OpenRouter Embeddings error (HTTP {response.status_code}): {error_detail}",
                        request=response.request,
                        response=response
                    )

                res_data = response.json()
                data_list = res_data.get("data", [])
                if not data_list:
                    raise ValueError("Empty embedding vector returned by OpenRouter API.")

                embedding = data_list[0].get("embedding", [])
                return embedding

            except httpx.TimeoutException as te:
                logger.error(f"Timeout calling OpenRouter API embeddings: {te}")
                raise TimeoutError("O servidor de embeddings demorou muito para responder. Tente novamente.")
            except Exception as e:
                logger.error(f"Error in OpenRouter generate_embedding: {e}")
                raise e
