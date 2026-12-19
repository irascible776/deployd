resource "aws_vpc" "ghostship" {
  cidr_block           = "10.42.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = {
    Name = "ghostship-vpc"
  }
}

resource "aws_subnet" "public" {
  vpc_id                  = aws_vpc.ghostship.id
  cidr_block              = "10.42.1.0/24"
  map_public_ip_on_launch = true

  tags = {
    Name = "ghostship-public-subnet"
  }
}

resource "aws_internet_gateway" "ghostship" {
  vpc_id = aws_vpc.ghostship.id

  tags = {
    Name = "ghostship-igw"
  }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.ghostship.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.ghostship.id
  }

  tags = {
    Name = "ghostship-public-rt"
  }
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

resource "aws_security_group" "k3s_node" {
  name        = "ghostship-k3s-node"
  description = "Allow HTTP/HTTPS only (plus optional owner SSH); keep 5432 and 6443 private"
  vpc_id      = aws_vpc.ghostship.id

  ingress {
    description = "HTTP via Traefik"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    description = "HTTPS via Traefik"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  dynamic "ingress" {
    for_each = var.allowed_ssh_cidr != "" ? [var.allowed_ssh_cidr] : []
    content {
      description = "Owner SSH access"
      from_port   = 22
      to_port     = 22
      protocol    = "tcp"
      cidr_blocks = [ingress.value]
    }
  }

  egress {
    description = "Outbound traffic for registry pulls and package updates"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

