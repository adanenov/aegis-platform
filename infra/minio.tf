resource "docker_volume" "minio_data" {
  name = "aegis-minio-data"
}

resource "docker_image" "minio" {
  name         = "minio/minio:RELEASE.2025-02-18T16-25-55Z"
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

  ports {
    internal = 9000
    external = 9000
  }

  ports {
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

resource "docker_image" "minio_mc" {
  name         = "minio/mc:RELEASE.2025-02-15T10-36-16Z"
  keep_locally = true
}

resource "docker_container" "minio_bucket_init" {
  name       = "aegis-minio-init"
  image      = docker_image.minio_mc.image_id
  must_run   = false
  attach     = true
  logs       = true
  depends_on = [docker_container.minio]

  entrypoint = ["/bin/sh", "-c"]
  command = [
    <<-EOT
      until mc alias set local http://aegis-minio:9000 ${var.minio_root_user} ${var.minio_root_password}; do
        echo "Waiting for MinIO..."
        sleep 2
      done
      mc mb --ignore-existing local/${var.velero_bucket}
      echo "Bucket ${var.velero_bucket} is ready."
    EOT
  ]

  networks_advanced {
    name = var.docker_network_name
  }
}
