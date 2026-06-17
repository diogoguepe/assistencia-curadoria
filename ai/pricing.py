from typing import Dict

MODEL_PRICING: Dict[str, Dict[str, float]] = {
    "gpt-4o-mini": {
        "input": 0.15,
        "output": 0.60
    },
    "gpt-4.1": {
        "input": 2.00,
        "output": 8.00
    }
}

def calculate_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Calculates the estimated cost in USD based on input and output tokens and model pricing."""
    # Normalize model name by discarding provider prefixes (e.g., "openai/gpt-4o-mini" -> "gpt-4o-mini")
    normalized_model = model.split("/")[-1] if "/" in model else model
    
    pricing = MODEL_PRICING.get(normalized_model, {"input": 0.0, "output": 0.0})
    
    input_cost = (prompt_tokens / 1_000_000.0) * pricing["input"]
    output_cost = (completion_tokens / 1_000_000.0) * pricing["output"]
    
    return round(input_cost + output_cost, 6)
