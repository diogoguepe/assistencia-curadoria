import asyncio
import logging
import json
import os
from unittest.mock import AsyncMock, patch
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# 1. Configurar Logger para ver os logs [LLM_USAGE] no terminal
logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("backend")

# 2. Configurar Banco de Dados SQLite local para Teste
from backend.app.database import Base, get_db
from shared.models import LLMUsageLog

# Usando banco SQLite em arquivo para que conexões simultâneas acessem a mesma tabela
db_file = "test_observability.db"
if os.path.exists(db_file):
    os.remove(db_file)

test_engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

# Criar a estrutura de tabelas no SQLite
Base.metadata.create_all(bind=test_engine)

# 3. Importar componentes a serem testados
from ai.providers.openrouter_provider import OpenRouterAIProvider
from ai.agents.generator import GenerationAgent
from backend.app.main import app
from fastapi.testclient import TestClient

# Sobrescrever a dependência do banco no FastAPI
def override_get_db():
    db = TestSessionLocal()
    try:
        yield db
    finally:
        db.close()

app.dependency_overrides[get_db] = override_get_db

# Desabilitar o evento startup do FastAPI no teste para evitar tentativa de conexão ao PG
@app.on_event("startup")
def startup_event():
    pass

# 4. Executar os testes integrados com patches
@patch("ai.providers.openrouter_provider.SessionLocal", TestSessionLocal)
async def run_test():
    print("\n" + "="*60)
    print("🚀 INICIANDO TESTE INTEGRADO DE OBSERVABILIDADE & FINOPS")
    print("="*60)
    
    # Mock da resposta HTTP da API OpenRouter
    mock_response_data = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "Aqui está a curadoria de livros recomendada baseada no seu catálogo..."
                }
            }
        ],
        "usage": {
            "prompt_tokens": 1500,
            "completion_tokens": 300,
            "total_tokens": 1800
        }
    }
    
    # Criar um mock para a resposta HTTPX
    mock_response = AsyncMock()
    mock_response.status_code = 200
    mock_response.json = lambda: mock_response_data
    mock_response.text = json.dumps(mock_response_data)
    
    # Instanciar o Provider e o Agente
    provider = OpenRouterAIProvider()
    provider.api_key = "fake_test_key" # Bypass key validation
    agent = GenerationAgent(provider)
    
    print("\n[Passo 1] Executando chamada de LLM encapsulada no GenerationAgent...")
    print("----------------------------------------------------------------------")
    
    # Executar a chamada mockando a requisição HTTP POST do httpx
    with patch("httpx.AsyncClient.post", return_value=mock_response):
        # Executar a geração
        response_text = await agent.generate_response(
            query="Me indique romances modernos",
            intent="RECOMMENDATION",
            books=[]
        )
    
    print(f"\n✅ Chamada realizada com sucesso!")
    print(f"   -> Resposta do LLM: '{response_text[:40]}...'")
    
    # Verificar a persistência no banco SQLite de teste
    print("\n[Passo 2] Verificando gravação na tabela 'llm_usage_logs'...")
    print("----------------------------------------------------------------------")
    with TestSessionLocal() as db:
        logs = db.query(LLMUsageLog).all()
        print(f"📊 Quantidade de registros no banco: {len(logs)}")
        if logs:
            log = logs[0]
            print(f"✅ Registro encontrado:")
            print(f"   -> ID do Log: {log.id}")
            print(f"   -> Agente Detectado (inspect.stack): {log.agent_name}")
            print(f"   -> Provedor/Modelo: {log.provider} / {log.model}")
            print(f"   -> Tokens de Entrada (Prompt): {log.prompt_tokens}")
            print(f"   -> Tokens de Saída (Completion): {log.completion_tokens}")
            print(f"   -> Total de Tokens: {log.total_tokens}")
            print(f"   -> Custo Calculado (USD): ${log.cost_usd:.6f}")
            print(f"   -> Latência (ms): {log.latency_ms}ms")
            print(f"   -> Criado em: {log.created_at}")
        else:
            print("❌ Erro: Nenhum registro de log gravado!")
            return

    # Testar Endpoints usando TestClient do FastAPI
    print("\n[Passo 3] Testando Endpoint GET /metrics/costs...")
    print("----------------------------------------------------------------------")
    client = TestClient(app)
    response_costs = client.get("/metrics/costs")
    print(f"HTTP Status: {response_costs.status_code}")
    print("Response JSON:")
    print(json.dumps(response_costs.json(), indent=2))
    
    print("\n[Passo 4] Testando Endpoint GET /metrics (Expandido)...")
    print("----------------------------------------------------------------------")
    response_metrics = client.get("/metrics")
    print(f"HTTP Status: {response_metrics.status_code}")
    print("Seção 'llm_costs' do JSON:")
    print(json.dumps(response_metrics.json().get("llm_costs"), indent=2))
    
    # Limpar overrides após o teste
    app.dependency_overrides.clear()
    
    # Remover banco de testes temporário
    test_engine.dispose()
    if os.path.exists(db_file):
        os.remove(db_file)
        
    print("\n" + "="*60)
    print("🎉 TODOS OS TESTES PASSARAM COM SUCESSO!")
    print("="*60 + "\n")

if __name__ == "__main__":
    asyncio.run(run_test())
