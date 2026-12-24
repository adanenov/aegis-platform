resource "docker_volume" "minio_data" {
  name = "aegis-minio-data"
}

resource "docker_image" "minio" {
  name         = "pgsty/minio:latest"
  keep_locally = true
}

resource "docker_container" "minio" {
  name    = "aegis-minio"
  image   = docker_image.minio.image_id
  restart = "unless-stopped"

  command = ["server", "/data", "--console-address", ":9001"]

  env = [
    "MINIO_ROOT_USER=${var.minio_root_user}",
    "MINIO_ROOT_PASSWORD=${var.minio_root_password}",
  ]

  # Только этот компьютер: кластер ходит в MinIO через внутреннюю сеть Docker
  ports {
    ip       = "127.0.0.1"
    internal = 9000
    external = 9000
  }

  ports {
    ip       = "127.0.0.1"
    internal = 9001
    external = 9001
  }

  volumes {
    volume_name    = docker_volume.minio_data.name
    container_path = "/data"
  }

  networks_advanced {
    name = var.docker_network_name
  }
}

resource "docker_image" "aws_cli" {
  name         = "amazon/aws-cli:latest"
  keep_locally = true
}

resource "docker_container" "minio_bucket_init" {
  name       = "aegis-minio-init"
  image      = docker_image.aws_cli.image_id
  must_run   = false
  attach     = true
  logs       = true
  depends_on = [docker_container.minio]

  env = [
    "AWS_ACCESS_KEY_ID=${var.minio_root_user}",
    "AWS_SECRET_ACCESS_KEY=${var.minio_root_password}",
    "AWS_DEFAULT_REGION=us-east-1",
  ]

  entrypoint = ["/bin/sh", "-c"]
  command = [
    <<-EOT
      until aws --endpoint-url http://aegis-minio:9000 s3 ls >/dev/null 2>&1; do
        echo "Waiting for MinIO..."
        sleep 2
      done
      aws --endpoint-url http://aegis-minio:9000 s3 mb s3://${var.velero_bucket} || true
      echo "Bucket ${var.velero_bucket} is ready."
    EOT
  ]

  networks_advanced {
    name = var.docker_network_name
  }
}
