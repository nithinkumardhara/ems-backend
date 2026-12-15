
pipeline {

    agent {
        label 'windows-docker-fastapi'
    }

    options {
        timestamps()
        disableConcurrentBuilds()
        skipDefaultCheckout(true)
    }

    environment {
        IMAGE_NAME = 'nithinvajra/ems-backend'
    }

    stages {

        // STAGE 1: CHECKOUT SOURCE CODE
        stage('Checkout Source Code') {

            steps {

                checkout scm

                script {
                    env.IMAGE_TAG = env.BUILD_NUMBER
                }

                echo 'GitHub source code downloaded successfully'
                echo "Docker image tag: ${env.IMAGE_TAG}"
            }
        }

        // STAGE 2: BUILD DOCKER IMAGE
        stage('Build Docker Image') {

            steps {

                bat '''
                    @echo off

                    echo Checking Docker connection...

                    docker version

                    if errorlevel 1 exit /b 1

                    echo Building FastAPI Docker image...

                    docker build --pull -t %IMAGE_NAME%:%IMAGE_TAG% .

                    if errorlevel 1 exit /b 1

                    echo Docker image built successfully.
                '''
            }
        }

        // STAGE 3: LOGIN AND PUSH TO DOCKER HUB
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

                        Write-Host "Logging in to Docker Hub..."

                        $env:DOCKER_HUB_PASSWORD |
                            docker login `
                                --username $env:DOCKER_HUB_USERNAME `
                                --password-stdin

                        if ($LASTEXITCODE -ne 0) {
                            throw "Docker Hub login failed."
                        }

                        Write-Host "Docker Hub login successful."

                        Write-Host "Pushing versioned image..."
                        docker push "$env:IMAGE_NAME`:$env:IMAGE_TAG"

                        if ($LASTEXITCODE -ne 0) {
                            throw "Versioned image push failed."
                        }

                        Write-Host "Creating latest tag..."
                        docker tag "$env:IMAGE_NAME`:$env:IMAGE_TAG" "$env:IMAGE_NAME`:latest"

                        if ($LASTEXITCODE -ne 0) {
                            throw "Docker image tagging failed."
                        }

                        Write-Host "Pushing latest image..."
                        docker push "$env:IMAGE_NAME`:latest"

                        if ($LASTEXITCODE -ne 0) {
                            throw "Latest image push failed."
                        }

                        Write-Host "Docker images pushed successfully."
                    '''
                }
            }
        }

    }

    post {

        success {

            echo '======================================'
            echo 'CI PIPELINE COMPLETED SUCCESSFULLY'
            echo '======================================'

            echo "Published image: nithinvajra/ems-backend:${env.BUILD_NUMBER}"
        }

        failure {

            echo 'CI PIPELINE FAILED'
            echo 'Please check the Jenkins Console Output.'
        }

        always {

            echo 'Cleaning Docker Hub login session...'

            bat(
                returnStatus: true,
                script: 'docker logout'
            )

            echo 'Pipeline execution finished.'
        }
    }
}
