from pydantic_settings import BaseSettings
from pydantic import AnyUrl


class Settings(BaseSettings):
	openrouter_api_key: str | None = None
	google_api_key: str | None = None
	cerebras_api_key: str | None = None
	app_base_url: str = "http://localhost:8000"
	app_name: str = "anythingweb"
	# database file path
	db_path: str = "./anythingweb.db"

	class Config:
		env_file = ".env"
		env_file_encoding = "utf-8"


settings = Settings()