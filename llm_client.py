import tomli
from openai import OpenAI

def load_config():
    with open("config.toml", "rb") as f:
        config = tomli.load(f)
    return config["llm"]

def test_llm_connection():
    config = load_config()
    base_url = config.get("base_url")
    api_key = config.get("api_key")
    model_name = config.get("model")
    
    print(f"Connecting to {base_url} using model {model_name}...")
    
    client = OpenAI(
        api_key=api_key,
        base_url=base_url
    )
    
    try:
        response = client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": "你是一个有用的助手"},
                {"role": "user", "content": "你好，请介绍一下你自己"}
            ]
        )
        
        print("\nResponse received:")
        print(response.choices[0].message.content)
        print("\nConnection test successful!")
        
    except Exception as e:
        print(f"\nError connecting to the API: {e}")

if __name__ == "__main__":
    test_llm_connection()