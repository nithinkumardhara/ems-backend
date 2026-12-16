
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

                        $username = $env:DOCKER_HUB_USERNAME.Trim()
                        $password = $env:DOCKER_HUB_PASSWORD.Trim()

                        Write-Host "Checking Jenkins credential binding..."
                        Write-Host "Docker Hub username: $username"
                        Write-Host "Token received: $(if ($password.Length -gt 0) { 'YES' } else { 'NO' })"
                        Write-Host "Token length: $($password.Length)"

                        if ([string]::IsNullOrWhiteSpace($username)) {
                            throw "Docker Hub username is empty."
                        }

                        if ([string]::IsNullOrWhiteSpace($password)) {
                            throw "Docker Hub token is empty."
                        }

                        # Write token to a temporary file without printing it.
                        $passwordFile = Join-Path $env:TEMP (
                            "dockerhub-" + [guid]::NewGuid().ToString("N") + ".txt"
                        )

                        try {
                            Set-Content -Path $passwordFile `
                                -Value $password `
                                -NoNewline `
                                -Encoding ASCII

                            Write-Host "Testing Docker Hub authentication..."

                            # Use CMD redirection to provide the token through stdin.
                            $cmdLine = 'docker login --username "' +
                                $username +
                                '" --password-stdin < "' +
                                $passwordFile +
                                '"'

                            & $env:ComSpec /d /c $cmdLine
                            $loginExitCode = $LASTEXITCODE

                            if ($loginExitCode -ne 0) {
                                throw "Docker Hub authentication failed. Exit code: $loginExitCode"
                            }

                            Write-Host "Docker Hub authentication successful."

                            # Continue with image publishing.
                            docker push "$env:IMAGE_NAME`:$env:IMAGE_TAG"

                            if ($LASTEXITCODE -ne 0) {
                                throw "Versioned image push failed."
                            }

                            docker tag "$env:IMAGE_NAME`:$env:IMAGE_TAG" "$env:IMAGE_NAME`:latest"

                            if ($LASTEXITCODE -ne 0) {
                                throw "Image tagging failed."
                            }

                            docker push "$env:IMAGE_NAME`:latest"

                            if ($LASTEXITCODE -ne 0) {
                                throw "Latest image push failed."
                            }

                            Write-Host "Both images pushed successfully."
                        }
                        finally {
                            if (Test-Path $passwordFile) {
                                Remove-Item $passwordFile -Force
                            }
                        }
                    '''
                }
            }
        }


        // STAGE 4: DEPLOY FASTAPI APPLICATION
        stage('Deploy FastAPI Application') {
            steps {
                powershell '''
                    $ErrorActionPreference = "Stop"

                    Write-Host "======================================"
                    Write-Host "STARTING FASTAPI DEPLOYMENT"
                    Write-Host "======================================"

                    Write-Host "Image: $env:IMAGE_NAME"
                    Write-Host "Tag: $env:IMAGE_TAG"

                    # Verify Docker Hub login is available.
                    Write-Host "Checking Docker connection..."
                    docker version

                    if ($LASTEXITCODE -ne 0) {
                        throw "Docker is not accessible."
                    }

                    # Execute the deployment script.
                    $deployScript = "C:\\EMS\\scripts\\deploy.ps1"

                    if (!(Test-Path $deployScript)) {
                        throw "Deployment script not found: $deployScript"
                    }

                    & $deployScript `
                        -ImageName $env:IMAGE_NAME `
                        -ImageTag $env:IMAGE_TAG

                    if ($LASTEXITCODE -ne 0) {
                        throw "Deployment script failed."
                    }

                    Write-Host "======================================"
                    Write-Host "FASTAPI DEPLOYMENT COMPLETED"
                    Write-Host "======================================"
                '''
            }
        }

    }

    post {

        success {

            echo '======================================'
            echo 'CI/CD PIPELINE COMPLETED SUCCESSFULLY'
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
