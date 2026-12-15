
pipeline {

    agent {
        label 'windows-docker-fastapi'
    }

    options {
        timestamps()
        disableConcurrentBuilds()
    }

    environment {
        IMAGE_NAME = 'nithinvajra/ems-backend'
    }

    stages {

        // STAGE 1: CHECKOUT
        stage('Checkout Source Code') {
            steps {

                checkout scm

                script {
                    env.IMAGE_TAG = env.BUILD_NUMBER
                }

                echo 'GitHub source code downloaded successfully'
            }
        }

        // STAGE 2: BUILD DOCKER IMAGE
        stage('Build Docker Image') {
            steps {

                bat '''
                    @echo off

                    echo Building FastAPI Docker image...

                    docker version

                    docker build --pull -t %IMAGE_NAME%:%IMAGE_TAG% .

                    if errorlevel 1 exit /b 1

                    echo Docker image built successfully.
                '''
            }
        }

        // STAGE 3: PUSH DOCKER IMAGE
        stage('Push Docker Image') {
            steps {

                withCredentials([
                    usernamePassword(
                        credentialsId: 'dockerhub-credentials',
                        usernameVariable: 'DOCKER_HUB_USERNAME',
                        passwordVariable: 'DOCKER_HUB_PASSWORD'
                    )
                ]) {

                    powershell '''
                        $ErrorActionPreference = "Stop"

                        try {

                            Write-Host "Logging in to Docker Hub..."

                            $env:DOCKER_HUB_PASSWORD |
                                docker login `
                                --username $env:DOCKER_HUB_USERNAME `
                                --password-stdin

                            if ($LASTEXITCODE -ne 0) {
                                throw "Docker Hub login failed"
                            }

                            Write-Host "Pushing versioned image..."

                            docker push "$env:IMAGE_NAME`:$env:IMAGE_TAG"

                            if ($LASTEXITCODE -ne 0) {
                                throw "Versioned image push failed"
                            }

                            Write-Host "Creating latest tag..."

                            docker tag `
                                "$env:IMAGE_NAME`:$env:IMAGE_TAG" `
                                "$env:IMAGE_NAME`:latest"

                            if ($LASTEXITCODE -ne 0) {
                                throw "Docker tagging failed"
                            }

                            Write-Host "Pushing latest image..."

                            docker push "$env:IMAGE_NAME`:latest"

                            if ($LASTEXITCODE -ne 0) {
                                throw "Latest image push failed"
                            }

                            Write-Host "Docker Hub push completed successfully"

                        }
                        finally {

                            Write-Host "Logging out from Docker Hub..."

                            docker logout

                        }
                    '''
                }
            }
        }
    }

    post {

        success {
            echo 'CI pipeline completed successfully!'
            echo 'Docker image published to Docker Hub.'
        }

        failure {
            echo 'CI pipeline failed. Check Console Output.'
        }

        always {
            echo 'Jenkins pipeline execution finished.'
        }
    }
}
