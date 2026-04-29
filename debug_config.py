import os
from dotenv import load_dotenv
from src.config import load_config

def debug():
    print("--- ENV RAW ---")
    with open(".env", "r") as f:
        for line in f:
            if "ANTHROPIC" in line:
                print(line.strip())
                
    print("\n--- LOADED VIA LOAD_DOTENV ---")
    load_dotenv(override=True)
    print(f"ENV PRIMARY: {os.getenv('ANTHROPIC_MODEL_PRIMARY')}")
    print(f"ENV FALLBACK: {os.getenv('ANTHROPIC_MODEL_FALLBACK')}")
    
    print("\n--- VIA LOAD_CONFIG() ---")
    cfg = load_config()
    print(f"CFG PRIMARY: {cfg.anthropic_model_primary}")
    print(f"CFG FALLBACK: {cfg.anthropic_model_fallback}")

if __name__ == "__main__":
    debug()
