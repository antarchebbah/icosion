use laravel::routing::Router;

async fn health() -> &'static str {
    "icosion-api:ok"
}

pub fn register(route: &mut Router) {
    route.get("/health", health);
}
