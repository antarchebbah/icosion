use std::process::ExitCode;

use laravel::{Application, config::database::ConnectionConfig};

pub mod domain;
mod routes;
pub mod seeders;

fn main() -> ExitCode {
    Application::configure()
        .with_config(|config, env| {
            // Laravel Rust defaults DB_CONNECTION to "postgres". Icosion is
            // SQLite-first, so use a local file when no explicit database URL
            // has been supplied. An explicit DATABASE_URL always wins.
            if env.get::<String>("DATABASE_URL").is_none()
                && env
                    .get::<String>("DB_CONNECTION")
                    .is_none_or(|connection| connection == "sqlite")
            {
                config.database.default = "sqlite".to_owned();
                config.database.add_connection(
                    "sqlite",
                    ConnectionConfig::new("sqlite://database/icosion.sqlite?mode=rwc"),
                );
            }
        })
        .with_migrations(laravel::db::migrations!("database/migrations"))
        .with_seeders(|seeders, _| {
            seeders.discover(env!("CARGO_CRATE_NAME"));
        })
        .with_routing(|routing, _| {
            routing.api_prefix("/api/v1");
            routing.api(routes::api::register);
            routing.health("/health");
        })
        .run()
}
